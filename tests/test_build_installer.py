"""Testes do instalador profissional (Inno Setup) e do pipeline de build."""
from __future__ import annotations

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

import build_installer  # noqa: E402


class TestInnoSetupScript(unittest.TestCase):
    def setUp(self):
        self.iss = (PROJECT_ROOT / "installer" / "MediaReleaseManager.iss").read_text(
            encoding="utf-8")

    def test_iss_tem_diretivas_de_instalador_profissional(self):
        for token in (
            "AppId=", "AppName=", "AppVersion=", "AppPublisher=",
            "DefaultDirName={autopf}", "OutputBaseFilename=",
            "SetupIconFile=", "UninstallDisplayIcon=", "UninstallDisplayName=",
            "PrivilegesRequired=lowest", "ArchitecturesAllowed=x64compatible",
            "LicenseFile=", "[Languages]", "BrazilianPortuguese.isl",
            "[Tasks]", "[Files]", "[Icons]", "[Run]", "[UninstallDelete]",
            "desktopicon", "postinstall skipifsilent", "CloseApplications=yes",
        ):
            self.assertIn(token, self.iss, f"diretiva ausente no .iss: {token}")

    def test_iss_embute_executavel_e_ffmpeg_sem_bat(self):
        self.assertIn("{#SourceDir}\\*", self.iss)
        self.assertIn("ffmpeg.exe", self.iss)
        self.assertIn("ffprobe.exe", self.iss)
        self.assertIn("{app}\\ffmpeg\\bin", self.iss)
        self.assertIn("MediaReleaseManager.exe", self.iss)
        self.assertNotIn(".bat", self.iss)

    def test_iss_embute_mediainfo_cli(self):
        self.assertIn("MediaInfo.exe", self.iss)
        self.assertIn("{app}\\mediainfo\\bin", self.iss)
        self.assertIn("LIBCURL.DLL", self.iss)
        self.assertIn("#ifndef MediainfoDir", self.iss)
        self.assertIn('Name: "{app}\\mediainfo"', self.iss)

    def test_iss_usa_variaveis_sobrescreviveis_pelo_build(self):
        self.assertIn("#ifndef MyAppVersion", self.iss)
        self.assertIn("#ifndef SourceDir", self.iss)
        self.assertIn("#ifndef FfmpegDir", self.iss)
        self.assertIn("#ifndef MediainfoDir", self.iss)
        self.assertIn("#ifndef OutputDir", self.iss)

    def test_info_before_existe(self):
        path = PROJECT_ROOT / "installer" / "INFO_BEFORE.txt"
        self.assertTrue(path.is_file())
        text = path.read_text(encoding="utf-8")
        self.assertIn("FFmpeg", text)
        self.assertIn("Python", text)


class TestBuildInstallerHelpers(unittest.TestCase):
    def test_versao_app_valida(self):
        version = build_installer.app_version()
        parts = version.split(".")
        self.assertGreaterEqual(len(parts), 2)
        self.assertTrue(all(p.isdigit() for p in parts))

    def test_stage_ffmpeg_extrai_do_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "ffmpeg.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("ffmpeg-7.0/bin/ffmpeg.exe", b"ffmpeg")
                zf.writestr("ffmpeg-7.0/bin/ffprobe.exe", b"ffprobe")
                zf.writestr("ffmpeg-7.0/README.txt", b"x")
            dest = root / "stage"
            with mock.patch("builtins.print"):
                result = build_installer.stage_ffmpeg(dest, archive=archive)
            self.assertEqual(result, dest)
            self.assertEqual((dest / "ffmpeg.exe").read_bytes(), b"ffmpeg")
            self.assertEqual((dest / "ffprobe.exe").read_bytes(), b"ffprobe")
            self.assertFalse((dest / "README.txt").exists())

    def test_stage_mediainfo_extrai_do_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "mediainfo.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("MediaInfo.exe", b"mediainfo-cli")
                zf.writestr("LIBCURL.DLL", b"libcurl")
                zf.writestr("LICENSE", b"bsd")
                zf.writestr("ReadMe.txt", b"x")
            dest = root / "stage"
            with mock.patch("builtins.print"):
                result = build_installer.stage_mediainfo(dest, archive=archive)
            self.assertEqual(result, dest)
            self.assertEqual((dest / "MediaInfo.exe").read_bytes(), b"mediainfo-cli")
            self.assertEqual((dest / "LIBCURL.DLL").read_bytes(), b"libcurl")
            self.assertEqual((dest / "LICENSE").read_bytes(), b"bsd")
            self.assertFalse((dest / "ReadMe.txt").exists())

    def test_find_iscc_explicito_e_ausente(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "ISCC.exe"
            fake.write_bytes(b"fake")
            self.assertEqual(build_installer.find_iscc(fake), fake)
        self.assertIsNone(build_installer.find_iscc(Path("/nao/existe/ISCC.exe")))
        with mock.patch.object(build_installer.os, "name", "posix"), \
             mock.patch.object(build_installer.shutil, "which", return_value=None), \
             mock.patch.dict(build_installer.os.environ, {}, clear=True):
            self.assertIsNone(build_installer.find_iscc())

    def test_iscc_command_passa_versoes_e_caminhos(self):
        cmd = build_installer.iscc_command(
            "iscc", version="1.2.3",
            source_dir=Path("/tmp/proj/dist/MediaReleaseManager"),
            ffmpeg_dir=Path("/tmp/proj/build/ffmpeg/bin"),
            mediainfo_dir=Path("/tmp/proj/build/mediainfo/bin"),
            output_dir=Path("/tmp/proj/dist/installer"),
        )
        self.assertEqual(cmd[0], "iscc")
        self.assertIn("/DMyAppVersion=1.2.3", cmd)
        self.assertTrue(any(a.startswith("/DSourceDir=") for a in cmd))
        self.assertTrue(any(a.startswith("/DFfmpegDir=") for a in cmd))
        self.assertTrue(any(a.startswith("/DMediainfoDir=") for a in cmd))
        self.assertTrue(any(a.startswith("/DOutputDir=") for a in cmd))
        self.assertTrue(cmd[-1].endswith("MediaReleaseManager.iss"))

    def test_iss_relative_tolera_unidades_diferentes(self):
        with mock.patch.object(build_installer.os.path, "relpath",
                               side_effect=ValueError("different drives")):
            value = build_installer._iss_relative(Path("D:/build/mediainfo/bin"),
                                                  Path("C:/proj/installer"))
        self.assertEqual(value, "D:\\build\\mediainfo\\bin")

    def test_compile_installer_executa_iscc_e_retorna_setup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out"
            seen = {}

            def fake_run(cmd, **kwargs):
                seen["cmd"] = cmd
                out.mkdir(parents=True, exist_ok=True)
                (out / "MediaReleaseManager-Setup-2.0.0.exe").write_bytes(b"setup")
                return SimpleNamespace(returncode=0)

            with mock.patch.object(build_installer.subprocess, "run", side_effect=fake_run), \
                 mock.patch("builtins.print"):
                setup = build_installer.compile_installer(
                    iscc="iscc", version="2.0.0",
                    source_dir=root / "dist",
                    ffmpeg_dir=root / "ffmpeg",
                    mediainfo_dir=root / "mediainfo",
                    output_dir=out,
                    iss=root / "app.iss",
                )
            self.assertEqual(setup, out / "MediaReleaseManager-Setup-2.0.0.exe")
            self.assertIn("/DMyAppVersion=2.0.0", seen["cmd"])

    def test_build_installer_prepare_only_nao_compila(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = root / "dist_app"
            app.mkdir()
            ff = root / "ffmpeg"
            ff.mkdir()
            (ff / "ffmpeg.exe").write_bytes(b"")
            (ff / "ffprobe.exe").write_bytes(b"")
            mi = root / "mediainfo" / "bin"
            mi.mkdir(parents=True)
            (mi / "MediaInfo.exe").write_bytes(b"")
            with mock.patch.object(build_installer, "DIST_APP", app), \
                 mock.patch.object(build_installer, "FFMPEG_STAGE", ff), \
                 mock.patch.object(build_installer, "MEDIAINFO_STAGE", mi), \
                 mock.patch.object(build_installer, "compile_installer") as compile_mock, \
                 mock.patch("builtins.print"):
                result = build_installer.build_installer(
                    version="1.0.0", skip_tests=True, skip_pyinstaller=True,
                    skip_ffmpeg=True, skip_mediainfo=True, prepare_only=True,
                )
            self.assertIsNone(result)
            compile_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
