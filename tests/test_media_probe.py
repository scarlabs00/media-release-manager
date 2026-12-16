"""Testes de FFprobe/idiomas e verificação DUAL (2 idiomas de áudio)."""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.media_probe import (  # noqa: E402
    MediaInfo,
    check_dual_audio,
    check_dual_folder,
    ensure_tool,
    mentions_dual,
    missing_tool_message,
    parse_probe_json,
    probe_file,
    summarize_dual,
    tool_path,
)

HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def make_multiaudio(dest: Path, languages: list[str | None]) -> Path:
    """Gera um vídeo curto com N faixas de áudio (idiomas opcionais por tag)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
           "-f", "lavfi", "-i", "testsrc=duration=1:size=160x120:rate=5"]
    for _ in languages:
        cmd += ["-f", "lavfi", "-i", "sine=frequency=440:duration=1"]
    cmd += ["-map", "0"]
    for i in range(1, len(languages) + 1):
        cmd += ["-map", str(i)]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-t", "1"]
    for i, lang in enumerate(languages):
        if lang:
            cmd += [f"-metadata:s:a:{i}", f"language={lang}"]
    cmd.append(str(dest))
    subprocess.run(cmd, check=True, capture_output=True)
    return dest


class TestDualDetection(unittest.TestCase):
    def test_mentions_dual(self):
        for text in ("720p.WEB-DL.H.264.DUAL-Grupo", "Serie.S01E01.DUAL.AUDIO.mkv",
                     "Serie S01 DUAL", "dual-audio", "Serie.Dual.mkv"):
            with self.subTest(text=text):
                self.assertTrue(mentions_dual(text))
        for text in ("720p.WEB-DL.H.264-Grupo", "DUALOGIA", "Serie.S01E01.Individual.mkv",
                     "", None, "Meu.Dualizado.Filme"):
            with self.subTest(text=text):
                self.assertFalse(mentions_dual(text))
        self.assertTrue(mentions_dual(None, "sem nada", "Show.DUAL.mkv"))

    def test_defaults_has_dual_key(self):
        import json
        data = json.loads((PROJECT_ROOT / "config" / "defaults.json").read_text(encoding="utf-8"))
        self.assertEqual(data["dual_audio_tracks"], 2)


class TestParseProbeJson(unittest.TestCase):
    def _sample(self):
        return {
            "format": {"format_name": "matroska,webm", "duration": "2700.5",
                       "size": "1500000000", "bit_rate": "4400000"},
            "streams": [
                {"index": 0, "codec_type": "video", "codec_name": "h264", "width": 1920,
                 "height": 1080, "avg_frame_rate": "24000/1001", "profile": "High",
                 "pix_fmt": "yuv420p", "color_transfer": "smpte2084",
                 "bit_rate": "3800000", "disposition": {"default": 1}},
                {"index": 1, "codec_type": "video", "codec_name": "mjpeg", "width": 500,
                 "height": 500, "disposition": {"attached_pic": 1}},
                {"index": 2, "codec_type": "audio", "codec_name": "eac3", "channels": 6,
                 "sample_rate": "48000", "bit_rate": "640000",
                 "tags": {"language": "pob", "title": "Dublado"},
                 "disposition": {"default": 1}},
                {"index": 3, "codec_type": "audio", "codec_name": "aac", "channels": 2,
                 "sample_rate": "48000", "tags": {"language": "eng"}, "disposition": {}},
                {"index": 4, "codec_type": "subtitle", "codec_name": "subrip"},
            ],
        }

    def test_parse(self):
        info = parse_probe_json(self._sample(), Path("ep.mkv"))
        self.assertEqual(info.container, "matroska,webm")
        self.assertAlmostEqual(info.duration or 0, 2700.5)
        self.assertEqual(len(info.video), 1)  # capa embutida ignorada
        v = info.video[0]
        self.assertEqual((v.codec, v.width, v.height), ("h264", 1920, 1080))
        self.assertAlmostEqual(v.fps or 0, 23.976, places=2)
        self.assertTrue(v.hdr)
        self.assertEqual(v.profile, "High")
        self.assertEqual(info.audio_count, 2)
        self.assertEqual([t.language_code for t in info.audio], ["pob", "eng"])
        self.assertEqual(info.audio[0].title, "Dublado")
        self.assertTrue(info.has_portuguese and info.has_english)
        self.assertEqual(info.declared_languages, ["pob", "eng"])
        self.assertEqual(info.audio_codecs_summary, "eac3 6ch | aac 2ch")
        self.assertIn("1920x1080", info.video_summary)
        self.assertEqual(info.subtitle_codecs, ["subrip"])

    def test_dual_statuses(self):
        base = parse_probe_json(self._sample(), Path("ep.mkv"))
        self.assertEqual(check_dual_audio(base).status, "ok")

        single = parse_probe_json({"format": {}, "streams": [
            {"index": 1, "codec_type": "audio", "codec_name": "aac", "tags": {"language": "por"}}]},
            Path("single.mkv"))
        result = check_dual_audio(single)
        self.assertEqual(result.status, "error")
        self.assertIn("DUAL exige 2", result.message)

        same_lang = parse_probe_json({"format": {}, "streams": [
            {"index": 1, "codec_type": "audio", "codec_name": "aac", "tags": {"language": "eng"}},
            {"index": 2, "codec_type": "audio", "codec_name": "aac", "tags": {"language": "eng"}}]},
            Path("same.mkv"))
        self.assertEqual(check_dual_audio(same_lang).status, "warn")

        untagged = parse_probe_json({"format": {}, "streams": [
            {"index": 1, "codec_type": "audio", "codec_name": "aac", "tags": {"language": "por"}},
            {"index": 2, "codec_type": "audio", "codec_name": "aac", "tags": {}}]},
            Path("untagged.mkv"))
        result = check_dual_audio(untagged)
        self.assertEqual(result.status, "unconfirmed")
        self.assertIn("sem tag", result.message)

        broken = MediaInfo(path=Path("bad.mkv"), error="falha")
        self.assertEqual(check_dual_audio(broken).status, "error")

    def test_required_three_languages(self):
        info = parse_probe_json(self._sample(), Path("ep.mkv"))
        self.assertEqual(check_dual_audio(info, required_languages=3).status, "error")
        # 3 faixas, mas só 2 idiomas declarados -> atenção
        three = parse_probe_json({"format": {}, "streams": [
            {"index": 1, "codec_type": "audio", "codec_name": "aac", "tags": {"language": "por"}},
            {"index": 2, "codec_type": "audio", "codec_name": "aac", "tags": {"language": "eng"}},
            {"index": 3, "codec_type": "audio", "codec_name": "aac", "tags": {"language": "eng"}}]},
            Path("three.mkv"))
        self.assertEqual(check_dual_audio(three, required_languages=3).status, "warn")

    def test_summarize(self):
        info = parse_probe_json(self._sample(), Path("ep.mkv"))
        summary = summarize_dual([check_dual_audio(info)])
        self.assertTrue(summary["all_ok"])
        self.assertEqual(summary["total"], 1)
        broken = MediaInfo(path=Path("bad.mkv"), error="x")
        summary2 = summarize_dual([check_dual_audio(info), check_dual_audio(broken)])
        self.assertFalse(summary2["all_ok"])
        self.assertEqual(len(summary2["failing"]), 1)


class TestProbeRobustness(unittest.TestCase):
    def test_probe_uses_utf8_even_on_windows(self):
        from unittest import mock
        completed = mock.Mock(returncode=0, stdout='{"format": {}, "streams": []}', stderr="")
        with mock.patch("core.media_probe.subprocess.run", return_value=completed) as run, \
                mock.patch("core.media_probe.tool_path", return_value="ffprobe"):
            probe_file(Path("ep.mkv"))
        self.assertEqual(run.call_args.kwargs.get("encoding"), "utf-8")
        self.assertEqual(run.call_args.kwargs.get("errors"), "replace")

    def test_empty_or_metadata_less_output_is_error_not_zero_audio(self):
        from unittest import mock
        for stdout in ("", "   ", "{", "{\n}"):
            with self.subTest(stdout=stdout):
                completed = mock.Mock(returncode=0, stdout=stdout, stderr="")
                with mock.patch("core.media_probe.subprocess.run", return_value=completed), \
                        mock.patch("core.media_probe.tool_path", return_value="ffprobe"):
                    info = probe_file(Path("ep.mkv"))
                self.assertFalse(info.ok)
                result = check_dual_audio(info)
                self.assertEqual(result.status, "error")
                self.assertIn("Não foi possível analisar", result.message)


class TestMissingTool(unittest.TestCase):
    def test_missing_ffprobe_message_single_and_actionable(self):
        self.assertIsNone(tool_path("definitely-not-a-real-tool-xyz"))
        message = missing_tool_message("ffprobe", "FFprobe")
        self.assertIn("FFprobe não encontrado", message)
        self.assertIn("winget install", message)
        self.assertIn("Configurações", message)

    def test_probe_file_without_tool_returns_message_not_crash(self):
        info = probe_file(Path("x.mkv"), ffprobe="definitely-not-a-real-tool-xyz")
        self.assertFalse(info.ok)
        self.assertIn("não encontrado", info.error)
        self.assertIn("winget install", info.error)

    def test_check_dual_folder_raises_once_without_ffprobe(self):
        files = [Path("a.mkv"), Path("b.mkv")]
        with self.assertRaises(RuntimeError) as ctx:
            check_dual_folder(files, ffprobe="definitely-not-a-real-tool-xyz")
        self.assertIn("FFprobe não encontrado", str(ctx.exception))

    def test_ensure_tool_found_and_missing(self):
        if shutil.which("ffprobe"):
            self.assertTrue(ensure_tool("ffprobe", "FFprobe"))
        with self.assertRaises(RuntimeError):
            ensure_tool("definitely-not-a-real-tool-xyz", "FFprobe")


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg/ffprobe indisponíveis")
class TestProbeRealFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_dual_audio_file(self):
        path = make_multiaudio(self.dir / "Serie.S01E01.DUAL-Grupo.mkv", ["por", "eng"])
        info = probe_file(path)
        self.assertTrue(info.ok, info.error)
        self.assertEqual(info.audio_count, 2)
        self.assertEqual(info.declared_languages, ["por", "eng"])
        self.assertTrue(info.has_portuguese and info.has_english)
        self.assertEqual(info.video[0].codec, "h264")
        self.assertEqual((info.video[0].width, info.video[0].height), (160, 120))
        self.assertEqual(check_dual_audio(info).status, "ok")

    def test_single_audio_fails_dual(self):
        path = make_multiaudio(self.dir / "Serie.S01E02.DUAL-Grupo.mkv", ["por"])
        result = check_dual_audio(probe_file(path))
        self.assertEqual(result.status, "error")
        self.assertEqual(result.audio_count, 1)

    def test_folder_dual_check_and_summary(self):
        files = [
            make_multiaudio(self.dir / "Serie.S01E01.DUAL-Grupo.mkv", ["por", "eng"]),
            make_multiaudio(self.dir / "Serie.S01E02.DUAL-Grupo.mkv", ["por", "eng"]),
            make_multiaudio(self.dir / "Serie.S01E03.DUAL-Grupo.mkv", ["por"]),
        ]
        results = check_dual_folder(files)
        self.assertEqual([r.status for r in results], ["ok", "ok", "error"])
        summary = summarize_dual(results)
        self.assertFalse(summary["all_ok"])
        self.assertEqual(summary["counts"]["ok"], 2)
        self.assertEqual([r.path.name for r in summary["failing"]],
                         ["Serie.S01E03.DUAL-Grupo.mkv"])


class TestHiddenProcess(unittest.TestCase):
    """No Windows, ffmpeg/ffprobe devem rodar sem abrir janela de console."""

    def test_kwargs_vazios_fora_do_windows(self):
        from unittest import mock
        from utils import helpers
        with mock.patch.object(helpers.os, "name", "posix"):
            self.assertEqual(helpers.hidden_process_kwargs(), {})

    def test_kwargs_no_windows_usam_create_no_window(self):
        from unittest import mock
        from utils import helpers

        class FakeStartup:
            dwFlags = 0
            wShowWindow = None

        with mock.patch.object(helpers.os, "name", "nt"), \
                mock.patch.object(helpers.subprocess, "STARTUPINFO", FakeStartup, create=True), \
                mock.patch.object(helpers.subprocess, "STARTF_USESHOWWINDOW", 1, create=True), \
                mock.patch.object(helpers.subprocess, "SW_HIDE", 0, create=True), \
                mock.patch.object(helpers.subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True):
            kwargs = helpers.hidden_process_kwargs()
        self.assertEqual(kwargs["creationflags"], 0x08000000)
        self.assertIsInstance(kwargs["startupinfo"], FakeStartup)
        self.assertTrue(kwargs["startupinfo"].dwFlags & 1)
        self.assertEqual(kwargs["startupinfo"].wShowWindow, 0)

    def test_probe_file_passa_os_kwargs_ao_subprocess(self):
        from unittest import mock
        completed = mock.Mock(returncode=0, stdout='{"format": {}, "streams": []}', stderr="")
        with mock.patch("core.media_probe.subprocess.run", return_value=completed) as run, \
                mock.patch("core.media_probe.tool_path", return_value="ffprobe"), \
                mock.patch("core.media_probe.hidden_process_kwargs", return_value={"creationflags": 99}):
            probe_file(Path("ep.mkv"))
        self.assertEqual(run.call_args.kwargs.get("creationflags"), 99)


if __name__ == "__main__":
    unittest.main(verbosity=2)
