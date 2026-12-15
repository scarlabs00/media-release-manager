"""Testes do relatório MediaInfo (a partir do JSON do FFprobe)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.mediainfo import (  # noqa: E402
    discover_media,
    format_bitrate,
    format_duration,
    format_fps,
    format_mediainfo_from_data,
    format_size,
)


def sample_probe() -> dict:
    return {
        "format": {
            "format_name": "matroska,webm",
            "format_long_name": "Matroska / WebM",
            "duration": "2648.0",
            "size": "425721856",
            "bit_rate": "1285000",
            "tags": {
                "title": "Titulo de Exemplo",
                "GENRE": ";;",
                "DESCRIPTION": "Descrição do episódio.",
                "DATE": "2003",
                "ENCODER": "Lavf62.3.100",
                "EPISODE_ID": "1",
                "SEASON_NUMBER": "3",
                "SHOW": "Serie",
            },
        },
        "streams": [
            {
                "index": 0, "codec_type": "video", "codec_name": "h264",
                "codec_long_name": "H.264 / AVC", "profile": "High", "level": 31,
                "width": 1280, "height": 720, "display_aspect_ratio": "16:9",
                "pix_fmt": "yuv420p", "avg_frame_rate": "24000/1001",
                "r_frame_rate": "24000/1001", "bit_rate": "811000",
                "color_range": "tv", "color_space": "bt709",
                "color_transfer": "bt709", "color_primaries": "bt709",
                "field_order": "progressive", "bits_per_raw_sample": "8",
                "disposition": {"default": 1, "forced": 0},
                "tags": {"ENCODER": "AVC Coding", "VENDOR_ID": "[0][0][0][0]"},
            },
            {
                "index": 1, "codec_type": "audio", "codec_name": "eac3",
                "channels": 2, "channel_layout": "stereo", "sample_rate": "48000",
                "bit_rate": "224000", "sample_fmt": "fltp",
                "disposition": {"default": 1, "forced": 0},
                "tags": {"language": "eng", "title": "English", "VENDOR_ID": "[0][0][0][0]"},
            },
            {
                "index": 2, "codec_type": "audio", "codec_name": "eac3",
                "channels": 2, "channel_layout": "stereo", "sample_rate": "48000",
                "bit_rate": "224000", "sample_fmt": "fltp",
                "disposition": {"default": 1, "forced": 0},
                "tags": {"language": "por", "title": "Português (Brasil)"},
            },
            {
                "index": 3, "codec_type": "subtitle", "codec_name": "subrip",
                "duration": "2609.0", "disposition": {"default": 1, "forced": 0},
                "tags": {"language": "por", "title": "Português (Brasil)",
                         "ENCODER": "Lavc62.11.100 srt"},
            },
            {
                "index": 5, "codec_type": "video", "codec_name": "png",
                "codec_long_name": "PNG (Portable Network Graphics) image",
                "width": 960, "height": 540, "display_aspect_ratio": "16:9",
                "pix_fmt": "rgb24", "disposition": {"attached_pic": 1},
                "tags": {"filename": "cover.png", "mimetype": "image/png"},
            },
        ],
    }


class TestFormatting(unittest.TestCase):
    def test_units(self):
        self.assertEqual(format_duration(2648), "44 min 8s")
        self.assertEqual(format_duration(5400), "1 h 30 min")
        self.assertEqual(format_duration(45), "45s")
        self.assertEqual(format_size(425721856), "406 MiB")
        self.assertEqual(format_size(74_100_000), "70.7 MiB")
        self.assertEqual(format_bitrate(1285000), "1 285 kb/s")
        self.assertEqual(format_fps("24000/1001"), "23.976 (24000/1001) FPS")
        self.assertEqual(format_fps("25/1"), "25 FPS")

    def test_mediainfo_sections_and_fields(self):
        text = format_mediainfo_from_data(sample_probe(), Path(r"C:\x\Serie.S03E01.mkv"))
        self.assertIn("Geral", text)
        self.assertIn("Formato                                  : Matroska", text)
        self.assertIn("Tamanho do arquivo                       : 406 MiB", text)
        self.assertIn("Duração                                  : 44 min 8s", text)
        self.assertIn("Título                                   : Titulo de Exemplo", text)
        self.assertIn("SHOW                                     : Serie", text)
        self.assertIn("Vídeo", text)
        self.assertIn("Perfil do Formato                        : High@L3.1", text)
        self.assertIn("Áudio #1", text)
        self.assertIn("Áudio #2", text)
        self.assertIn("Nome Comercial                           : Dolby Digital Plus", text)
        self.assertIn("Idioma                                   : Inglês", text)
        self.assertIn("Idioma                                   : Português", text)
        self.assertIn("Texto", text)
        self.assertIn("Formato                                  : UTF-8", text)
        self.assertIn("Imagem", text)
        self.assertIn("Tipo                                     : Capa", text)
        self.assertIn("Descrição da capa                        : cover.png", text)


class TestDiscoverMedia(unittest.TestCase):
    def test_file_and_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            movie = root / "Filme.2020.mkv"
            movie.write_bytes(b"x")
            self.assertEqual(discover_media(movie), [movie])

            season = root / "Serie S01"
            season.mkdir()
            for i in (1, 2):
                (season / f"serie.s01e0{i}.mkv").write_bytes(b"x")
            self.assertEqual([p.name for p in discover_media(season)],
                             ["serie.s01e01.mkv", "serie.s01e02.mkv"])

            unparsed = root / "SemEp"
            unparsed.mkdir()
            (unparsed / "b.mkv").write_bytes(b"x")
            (unparsed / "a.mkv").write_bytes(b"x")
            self.assertEqual([p.name for p in discover_media(unparsed)],
                             ["a.mkv", "b.mkv"])
            with self.assertRaises(FileNotFoundError):
                discover_media(root / "nao-existe")


if __name__ == "__main__":
    unittest.main(verbosity=2)
