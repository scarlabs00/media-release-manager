"""Testes do remux MP4 -> MKV com FFmpeg real (pulados se ffmpeg não existir)."""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.remuxer import (  # noqa: E402
    build_remux_command,
    find_remux_candidates,
    probe_streams,
    remux_batch,
    remux_file,
)

HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def make_sample_mp4(dest: Path, with_subtitle: bool = True) -> Path:
    srt = dest.with_suffix(".srt")
    srt.write_text("1\n00:00:00,000 --> 00:00:00,800\nLegenda teste\n", encoding="utf-8")
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc=duration=1:size=160x120:rate=25",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
    ]
    if with_subtitle:
        cmd += ["-i", str(srt)]
    cmd += ["-map", "0", "-map", "1"]
    if with_subtitle:
        cmd += ["-map", "2"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-t", "1"]
    if with_subtitle:
        cmd += ["-c:s", "mov_text"]
    cmd.append(str(dest))
    subprocess.run(cmd, check=True, capture_output=True)
    return dest


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg/ffprobe indisponíveis")
class TestRemux(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.mp4 = make_sample_mp4(self.dir / "Serie.S01E07.1080p.WEB-DL.H.264.DUAL-Grupo.mp4")

    def tearDown(self):
        self.tmp.cleanup()

    def test_command_maps_all_streams_and_converts_mov_text(self):
        streams = probe_streams(self.mp4)
        cmd = build_remux_command(self.mp4, self.dir / "out.mkv", streams=streams)
        joined = " ".join(str(c) for c in cmd)
        self.assertIn("-map 0", joined)
        self.assertIn("-c copy", joined)
        self.assertIn("-c:s srt", joined)  # mov_text -> srt
        self.assertTrue(cmd[-1].endswith("out.mkv"))

    def test_remux_mp4_to_mkv_lossless(self):
        src_streams = probe_streams(self.mp4)
        result = remux_file(self.mp4)
        self.assertEqual(result.status, "ok", result.message)
        self.assertTrue(result.dest.is_file())
        self.assertEqual(result.dest, self.mp4.with_suffix(".mkv"))
        self.assertEqual(result.dest.suffix, ".mkv")
        self.assertFalse(self.mp4.with_name(self.mp4.stem + ".partial.mkv").exists())

        out_streams = probe_streams(result.dest)
        self.assertEqual(len(out_streams), len(src_streams))
        codecs_before = [s["codec_name"] for s in src_streams]
        codecs_after = [s["codec_name"] for s in out_streams]
        self.assertEqual(codecs_before[0], codecs_after[0])  # vídeo copiado
        self.assertEqual(codecs_before[1], codecs_after[1])  # áudio copiado
        self.assertEqual(codecs_after[2], "subrip")          # legenda convertida
        self.assertIn("matroska", subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=format_name",
             "-of", "csv=p=0", str(result.dest)], capture_output=True, text=True
        ).stdout)
        self.assertGreater(result.size_after, 0)
        self.assertAlmostEqual(result.duration or 0, 1.0, delta=0.5)

    def test_does_not_overwrite_existing(self):
        dest = self.dir / "existente.mkv"
        dest.write_bytes(b"conteudo-original")
        result = remux_file(self.mp4, dest)
        self.assertEqual(result.status, "skipped")
        self.assertEqual(dest.read_bytes(), b"conteudo-original")

    def test_overwrite_when_explicit(self):
        dest = self.dir / "existente.mkv"
        dest.write_bytes(b"antigo")
        result = remux_file(self.mp4, dest, overwrite=True)
        self.assertEqual(result.status, "ok")
        self.assertGreater(dest.stat().st_size, 100)

    def test_dest_dir(self):
        out = self.dir / "MKV"
        result = remux_file(self.mp4, dest_dir=out)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.dest, out / f"{self.mp4.stem}.mkv")

    def test_invalid_source(self):
        bad = self.dir / "quebrado.mp4"
        bad.write_bytes(b"nao-e-video")
        result = remux_file(bad)
        self.assertEqual(result.status, "error")
        self.assertFalse(bad.with_suffix(".mkv").exists())

    def test_cancel_removes_partial(self):
        cancel = threading.Event()
        cancel.set()
        result = remux_file(self.mp4, cancel=cancel)
        self.assertEqual(result.status, "cancelled")
        self.assertFalse(self.mp4.with_suffix(".mkv").exists())
        self.assertFalse(self.mp4.with_name(self.mp4.stem + ".partial.mkv").exists())
        self.assertTrue(self.mp4.is_file())  # original preservado

    def test_progress_reaches_100(self):
        seen: list[float] = []
        result = remux_file(self.mp4, progress=seen.append)
        self.assertEqual(result.status, "ok", result.message)
        self.assertTrue(seen)
        self.assertEqual(seen[-1], 100.0)

    def test_batch_continues_after_error(self):
        second = make_sample_mp4(self.dir / "ep02.mp4", with_subtitle=False)
        bad = self.dir / "ep03.mp4"
        bad.write_bytes(b"lixo")
        progress_events: list[tuple[int, int]] = []
        results = remux_batch(
            [self.mp4, bad, second],
            on_progress=lambda i, t, pct: progress_events.append((i, t)),
            on_file_done=lambda i, t, r: None,
        )
        self.assertEqual([r.status for r in results], ["ok", "error", "ok"])
        self.assertTrue(self.mp4.with_suffix(".mkv").exists())
        self.assertTrue(second.with_suffix(".mkv").exists())
        self.assertTrue(any(i == 1 and t == 3 for i, t in progress_events))

    def test_find_candidates(self):
        (self.dir / "outro.MP4").write_bytes(b"x")
        (self.dir / "ignorar.txt").write_text("x", encoding="utf-8")
        files = find_remux_candidates(self.dir)
        self.assertEqual([f.name for f in files], [
            "outro.MP4", "Serie.S01E07.1080p.WEB-DL.H.264.DUAL-Grupo.mp4"])
        with self.assertRaises(NotADirectoryError):
            find_remux_candidates(self.dir / "nao-existe")


if __name__ == "__main__":
    unittest.main(verbosity=2)
