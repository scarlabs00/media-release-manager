"""Testes do instalador (tools/instalar.py), do bootstrap instalar.bat e do FFmpeg local."""
from __future__ import annotations

import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "tools"))

import instalar  # noqa: E402


class TestPythonCheck(unittest.TestCase):
    def test_versao_antiga_falha(self):
        ok, msg = instalar.check_python((3, 9, 18))
        self.assertFalse(ok)
        self.assertIn("3.9", msg)

    def test_versao_minima_avisa(self):
        ok, msg = instalar.check_python((3, 10, 0))
        self.assertTrue(ok)
        self.assertIn("recomendado 3.13", msg)

    def test_versao_recomendada(self):
        ok, msg = instalar.check_python((3, 13, 9))
        self.assertTrue(ok)
        self.assertIn("recomendada", msg)


class TestFFmpegInstalacao(unittest.TestCase):
    def _make_zip(self, path: Path, with_probe: bool = True) -> Path:
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("ffmpeg-7.0-essentials_build/bin/ffmpeg.exe", b"fake-ffmpeg")
            if with_probe:
                zf.writestr("ffmpeg-7.0-essentials_build/bin/ffprobe.exe", b"fake-ffprobe")
            zf.writestr("ffmpeg-7.0-essentials_build/README.txt", b"readme")
            zf.writestr("ffmpeg-7.0-essentials_build/ffmpeg.exe", b"fora-do-bin")
        return path

    def test_extrai_somente_bin(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = self._make_zip(root / "ffmpeg.zip")
            target = root / "ffmpeg" / "bin"
            instalar.extract_ffmpeg_zip(archive, target)
            self.assertTrue((target / "ffmpeg.exe").is_file())
            self.assertTrue((target / "ffprobe.exe").is_file())
            self.assertFalse((target / "README.txt").exists())
            self.assertEqual((target / "ffmpeg.exe").read_bytes(), b"fake-ffmpeg")

    def test_zip_sem_ffprobe_falha(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = self._make_zip(Path(tmp) / "ffmpeg.zip", with_probe=False)
            with self.assertRaises(instalar.InstallerError):
                instalar.extract_ffmpeg_zip(archive, Path(tmp) / "bin")

    def test_install_ffmpeg_usa_zip_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = self._make_zip(root / "ffmpeg.zip")
            with mock.patch.object(instalar, "_exe_name", return_value="ffmpeg.exe"), \
                 mock.patch.object(instalar.subprocess, "run",
                                   return_value=SimpleNamespace(returncode=0)):
                target = instalar.install_ffmpeg(root / "appdata", archive=archive)
            self.assertEqual(target, root / "appdata" / "ffmpeg" / "bin")
            self.assertTrue((target / "ffmpeg.exe").is_file())

    def test_arquivo_ausente_falha(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(instalar.InstallerError):
                instalar.install_ffmpeg(Path(tmp) / "appdata",
                                        archive=Path(tmp) / "nao-existe.zip")

    def test_find_ffmpeg_encontra_instalacao_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_data = Path(tmp)
            bin_dir = app_data / "ffmpeg" / "bin"
            bin_dir.mkdir(parents=True)
            for tool in instalar.FFMPEG_TOOLS:
                (bin_dir / instalar._exe_name(tool)).write_bytes(b"")
            with mock.patch.object(instalar.shutil, "which", return_value=None):
                found = instalar.find_ffmpeg(app_data)
            self.assertIsNotNone(found["ffmpeg"])
            self.assertIsNotNone(found["ffprobe"])

    def test_download_file_com_progresso(self):
        payload = b"x" * (3 * 1024 * 1024)

        class FakeResponse(io.BytesIO):
            headers = {"Content-Length": str(len(payload))}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.close()

        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "ffmpeg.zip"
            with mock.patch("builtins.print"):
                instalar.download_file("https://exemplo/ffmpeg.zip", dest,
                                       opener=lambda url, timeout=0: FakeResponse(payload))
            self.assertEqual(dest.read_bytes(), payload)
            self.assertFalse(dest.with_suffix(".zip.part").exists())


class TestMediaInfoInstalacao(unittest.TestCase):
    def _make_zip(self, path: Path) -> Path:
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("MediaInfo.exe", b"fake-mediainfo-cli")
            zf.writestr("LIBCURL.DLL", b"fake-libcurl")
            zf.writestr("LICENSE", b"bsd-2-clause")
            zf.writestr("Contrib/CLI_Help.doc", b"help")
        return path

    def test_extrai_mediainfo_e_dependencias(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = self._make_zip(root / "mediainfo.zip")
            target = root / "mediainfo" / "bin"
            instalar.extract_mediainfo_zip(archive, target)
            self.assertEqual((target / "MediaInfo.exe").read_bytes(), b"fake-mediainfo-cli")
            self.assertEqual((target / "LIBCURL.DLL").read_bytes(), b"fake-libcurl")
            self.assertEqual((target / "LICENSE").read_bytes(), b"bsd-2-clause")
            self.assertFalse((target / "Contrib").exists())

    def test_zip_sem_mediainfo_falha(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "vazio.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("Outro.exe", b"x")
            with self.assertRaises(instalar.InstallerError):
                instalar.extract_mediainfo_zip(archive, Path(tmp) / "bin")

    def test_install_mediainfo_usa_zip_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = self._make_zip(root / "mediainfo.zip")
            with mock.patch.object(
                instalar.subprocess, "run",
                return_value=SimpleNamespace(returncode=0,
                                             stdout="MediaInfo Command line", stderr=""),
            ):
                target = instalar.install_mediainfo(root / "appdata", archive=archive)
            self.assertEqual(target, root / "appdata" / "mediainfo" / "bin")
            self.assertTrue((target / "MediaInfo.exe").is_file())

    def test_arquivo_ausente_falha(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(instalar.InstallerError):
                instalar.install_mediainfo(Path(tmp) / "appdata",
                                           archive=Path(tmp) / "nao-existe.zip")

    def test_find_mediainfo_encontra_instalacao_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_data = Path(tmp)
            bin_dir = app_data / "mediainfo" / "bin"
            bin_dir.mkdir(parents=True)
            (bin_dir / instalar.MEDIAINFO_EXE).write_bytes(b"")
            with mock.patch.object(instalar.shutil, "which", return_value=None):
                found = instalar.find_mediainfo(app_data)
            self.assertEqual(found, bin_dir / instalar.MEDIAINFO_EXE)

    def test_find_mediainfo_usa_path(self):
        with mock.patch.object(instalar.shutil, "which",
                               return_value="/usr/bin/mediainfo"):
            self.assertEqual(instalar.find_mediainfo(Path("/tmp/x")), Path("/usr/bin/mediainfo"))


class TestVenvEShortcuts(unittest.TestCase):
    def test_venv_python_por_so(self):
        venv = Path("/tmp/qualquer/.venv")
        expected = (venv / "Scripts" / "python.exe") if instalar.os.name == "nt" \
            else (venv / "bin" / "python")
        self.assertEqual(instalar.venv_python(venv), expected)

    def test_ensure_venv_reaproveita_existente(self):
        with tempfile.TemporaryDirectory() as tmp:
            venv = Path(tmp) / ".venv"
            py = instalar.venv_python(venv)
            py.parent.mkdir(parents=True)
            py.write_bytes(b"fake")
            with mock.patch.object(instalar.subprocess, "run",
                                   return_value=SimpleNamespace(returncode=0)) as run:
                result = instalar.ensure_venv(venv=venv)
            self.assertEqual(result, py)
            self.assertEqual(run.call_count, 1)
            self.assertIn("import sys", run.call_args[0][0][-1])

    def test_ensure_venv_recria_quebrado(self):
        with tempfile.TemporaryDirectory() as tmp:
            venv = Path(tmp) / ".venv"
            py = instalar.venv_python(venv)
            py.parent.mkdir(parents=True)
            py.write_bytes(b"fake")
            calls = []

            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                if "-c" in cmd:
                    return SimpleNamespace(returncode=1)
                # simula criação do venv pelo python base
                py.parent.mkdir(parents=True, exist_ok=True)
                py.write_bytes(b"novo")
                return SimpleNamespace(returncode=0)

            with mock.patch.object(instalar.subprocess, "run", side_effect=fake_run):
                result = instalar.ensure_venv(base_python="/usr/bin/python3", venv=venv)
            self.assertEqual(result, py)
            self.assertTrue(any("-m" in c and "venv" in c for c in calls))

    def test_shortcut_script_escapa_aspas_e_cria_dois_atalhos(self):
        exe = Path(r"C:\Apps\Media Release Manager's\MediaReleaseManager.exe")
        script = instalar.shortcut_script(exe, name="Media Release Manager")
        self.assertIn("New-Object -ComObject WScript.Shell", script)
        self.assertIn("[Environment]::GetFolderPath('Desktop')", script)
        self.assertIn("[Environment]::GetFolderPath('Programs')", script)
        self.assertIn("Media Release Manager''s", script)  # aspa simples duplicada
        self.assertEqual(script.count(".lnk"), 2)

    def test_create_shortcuts_ignora_fora_do_windows(self):
        with mock.patch.object(instalar.os, "name", "posix"), mock.patch("builtins.print"):
            self.assertFalse(instalar.create_shortcuts(Path("/tmp/x")))


class TestCheckEMain(unittest.TestCase):
    def test_check_environment_reporta_faltas(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_data = Path(tmp)
            with mock.patch.object(instalar, "has_tkinter", return_value=False), \
                 mock.patch.object(instalar.shutil, "which", return_value=None):
                ok, results = instalar.check_environment(app_data=app_data)
            self.assertFalse(ok)
            labels = {item: status for status, item, _ in results}
            self.assertEqual(labels["tkinter"], "FALHA")
            self.assertEqual(labels["ffmpeg"], "FALHA")
            self.assertEqual(labels["ffprobe"], "FALHA")

    def test_main_check_retorna_codigo_conforme_resultado(self):
        with mock.patch.object(instalar, "check_environment",
                               return_value=(True, [("OK", "Python", "3.13")])), \
             mock.patch("builtins.print"):
            self.assertEqual(instalar.main(["--check"]), 0)
        with mock.patch.object(instalar, "check_environment",
                               return_value=(False, [("FALHA", "ffmpeg", "nao")])), \
             mock.patch("builtins.print"):
            self.assertEqual(instalar.main(["--check"]), 1)

    def test_main_falha_sem_tkinter(self):
        with mock.patch.object(instalar, "check_python", return_value=(True, "ok")), \
             mock.patch.object(instalar, "has_tkinter", return_value=False), \
             mock.patch("builtins.print"):
            self.assertEqual(instalar.main([]), 1)


class TestBootstrapBatch(unittest.TestCase):
    def test_instalar_bat_cobre_python_ffmpeg_e_chamada_do_python(self):
        text = (PROJECT_ROOT / "instalar.bat").read_text(encoding="utf-8")
        self.assertIn("Python.Python.3.13", text)  # winget
        self.assertIn("python.org/ftp/python", text)  # download direto
        self.assertIn("Include_tcltk=1", text)
        self.assertIn("tools\\instalar.py", text)
        self.assertIn("--check", text)
        self.assertIn("py -3.13", text)

    def test_media_probe_encontra_ffmpeg_embutido_ao_lado_do_exe(self):
        from core import media_probe

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe_dir = root / "app"
            bin_dir = exe_dir / "ffmpeg" / "bin"
            bin_dir.mkdir(parents=True)
            name = "ffmpeg.exe" if instalar.os.name == "nt" else "ffmpeg"
            local = bin_dir / name
            local.write_bytes(b"fake")
            app_data = root / "appdata"
            app_data.mkdir()
            fake_exe = exe_dir / "MediaReleaseManager.exe"
            fake_exe.write_bytes(b"")
            with mock.patch.object(media_probe, "app_data_dir", return_value=app_data), \
                 mock.patch.object(media_probe.shutil, "which", return_value=None), \
                 mock.patch.object(media_probe.sys, "frozen", True, create=True), \
                 mock.patch.object(media_probe.sys, "executable", str(fake_exe)):
                found = media_probe.tool_path("ffmpeg") or ""
                self.assertEqual(Path(found).resolve(), local.resolve())

    def test_media_probe_encontra_ffmpeg_local_do_instalador(self):
        from core import media_probe

        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            bin_dir = data / "ffmpeg" / "bin"
            bin_dir.mkdir(parents=True)
            local = bin_dir / ("ffmpeg.exe" if instalar.os.name == "nt" else "ffmpeg")
            local.write_bytes(b"fake")
            with mock.patch.object(media_probe, "app_data_dir", return_value=data), \
                 mock.patch.object(media_probe.shutil, "which", return_value=None):
                self.assertEqual(media_probe.tool_path("ffmpeg"), str(local))
                self.assertIsNone(media_probe.tool_path("outra-coisa"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
