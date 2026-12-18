"""Testes do relatório MediaInfo (a partir do JSON do FFprobe)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.mediainfo import (  # noqa: E402
    discover_media,
    find_mediainfo_cli,
    format_bitrate,
    format_duration,
    format_fps,
    format_fps_plain,
    format_mediainfo_from_cli_json,
    format_mediainfo_from_data,
    format_size,
    mkv_doctype_version,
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

    def test_mediainfo_numbers(self):
        # mesmo arredondamento/truncamento do MediaInfo
        self.assertEqual(format_duration(2525.7), "42 min 5s")
        self.assertEqual(format_size(4101755), "3.91 MiB")
        self.assertEqual(format_size(1058013184), "1 009 MiB")
        self.assertEqual(format_size(632), "632 Bytes")
        self.assertEqual(format_fps_plain("24000/1001"), "23.976 FPS")
        self.assertEqual(format_fps_plain("25/1"), "25 FPS")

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

    def test_ffprobe_fallback_uses_real_stream_data(self):
        # Sem taxa de bits da faixa no JSON do FFprobe (caso típico de MKV):
        # usa o tamanho real dos pacotes e o fim real da legenda.
        data = sample_probe()
        data["format"]["duration"] = "2526.0"
        data["format"]["size"] = "1105956864"
        data["format"]["bit_rate"] = "3507443"
        video = data["streams"][0]
        video.pop("bit_rate", None)
        video.pop("refs", None)
        video["duration"] = "2525.0"
        video["tags"]["DURATION"] = "00:42:05.000000000"
        audio = data["streams"][1]
        audio["bit_rate"] = "640000"
        audio["channels"] = 6
        audio["channel_layout"] = "5.1"
        audio["sample_rate"] = "48000"
        audio.pop("duration", None)
        audio["tags"]["DURATION"] = "00:42:05.000000000"
        sub = data["streams"][3]
        sub["tags"]["DURATION"] = "00:42:06.000000000"  # tag errada (duração do vídeo)
        stats = {
            0: {"size": 680_700_000, "end": 2525.0},
            1: {"size": 200_000_000, "end": 2525.0},
            3: {"size": 80_000, "end": 2355.0},  # 39 min 15s
        }
        text = format_mediainfo_from_data(
            data, Path(r"C:\x\Serie.S06E01.mkv"), stats=stats,
            h264={"refs": 4, "cabac": True}, mkv_version=4,
        )
        self.assertIn("Versão do Formato                        : Version 4", text)
        self.assertIn("Formato/Informações                      : Advanced Video Codec", text)
        self.assertIn("Conf. do Formato                         : CABAC / 4 Ref Frames", text)
        self.assertIn("Conf do Formato, CABAC                   : Sim", text)
        self.assertIn("Conf do Formato, Quadros de Ref.         : 4 quadros", text)
        self.assertIn("Taxa de bits                             : 2 157 kb/s", text)
        self.assertIn("Bits/(Pixels*Quadros)", text)
        self.assertIn("Tamanho do Fluxo", text)
        self.assertIn("Taxa de quadros                          : 31.250 FPS (1536 SPF)", text)
        # duração real da legenda (último evento) e não a do vídeo
        self.assertIn("Duração                                  : 39 min 15s", text)


class TestMediaInfoCliFormatter(unittest.TestCase):
    def test_cli_json_matches_mediainfo_layout(self):
        data = {
            "media": {
                "track": [
                    {
                        "@type": "General",
                        "UniqueID": "106609322554357393136610335817151446040",
                        "Format": "Matroska",
                        "Format_Version": "4",
                        "FileSize": "1105956864",
                        "Duration": "2525.76",
                        "OverallBitRate": "3507443",
                        "FrameRate": "23.976",
                        "Title": "Chicago PD season 6",
                        "Genre": ";;",
                        "Description": "Descrição do episódio.",
                        "Recorded_Date": "2014",
                        "Encoded_Application": "Lavf62.3.100",
                        "Encoded_Library": "Lavf62.3.100",
                        "Cover": "Yes",
                        "Cover_Description": "cover.png",
                        "Cover_Type": "Cover",
                        "Cover_Mime": "image/png",
                        "extra": {
                            "ErrorDetectionType": "Per level 1",
                            "Attachments": "cover.png",
                            "EPISODE_ID": "1",
                            "SEASON_NUMBER": "6",
                            "SHOW": "Chicago P.D.",
                        },
                    },
                    {
                        "@type": "Video",
                        "ID": "1",
                        "Format": "AVC",
                        "Format_Profile": "High",
                        "Format_Level": "4",
                        "Format_Settings_CABAC": "Yes",
                        "Format_Settings_RefFrames": "4",
                        "CodecID": "V_MPEG4/ISO/AVC",
                        "Duration": "2525.000",
                        "BitRate": "2157000",
                        "Width": "1920",
                        "Height": "1080",
                        "DisplayAspectRatio": "1.778",
                        "PixelAspectRatio": "1.000",
                        "FrameRate_Mode": "CFR",
                        "FrameRate": "23.976",
                        "FrameRate_Num": "24000",
                        "FrameRate_Den": "1001",
                        "ColorSpace": "YUV",
                        "ChromaSubsampling": "4:2:0",
                        "BitDepth": "8",
                        "ScanType": "Progressive",
                        "Encoded_Library": "AVC Coding",
                        "Default": "Yes",
                        "Forced": "No",
                        "colour_range": "Limited",
                        "colour_primaries": "BT.709",
                        "transfer_characteristics": "BT.709",
                        "matrix_coefficients": "BT.709",
                        "extra": {"VENDOR_ID": "[0][0][0][0]"},
                    },
                    {
                        "@type": "Audio",
                        "ID": "2",
                        "Format": "E-AC-3",
                        "Format_Commercial_IfAny": "Dolby Digital Plus",
                        "CodecID": "A_EAC3",
                        "Duration": "2525.000",
                        "BitRate_Mode": "CBR",
                        "BitRate": "640000",
                        "Channels": "6",
                        "ChannelLayout": "L R C LFE Ls Rs",
                        "SamplingRate": "48000",
                        "SamplesPerFrame": "1536",
                        "FrameRate": "31.250",
                        "BitDepth": "32",
                        "Compression_Mode": "Lossy",
                        "StreamSize": "202000000",
                        "Title": "English",
                        "Language": "en",
                        "ServiceKind": "CM",
                        "Default": "Yes",
                        "Forced": "No",
                        "extra": {
                            "VENDOR_ID": "[0][0][0][0]",
                            "bsid": "16",
                            "dialnorm": "-23",
                            "compr": "-0.28",
                            "dmixmod": "Lo/Ro",
                            "ltrtcmixlev": "-3.0",
                            "acmod": "7",
                            "lfeon": "1",
                            "dialnorm_Average": "-23",
                            "dialnorm_Minimum": "-23",
                            "dialnorm_Maximum": "-23",
                        },
                    },
                    {
                        "@type": "Text",
                        "ID": "4",
                        "Format": "UTF-8",
                        "CodecID": "S_TEXT/UTF8",
                        "Duration": "2355.000",
                        "Title": "Português (Brasil)",
                        "Encoded_Library": "Lavc62.11.100 srt",
                        "Language": "pt",
                        "Default": "No",
                        "Forced": "No",
                    },
                    {
                        "@type": "Image",
                        "Type": "Cover",
                        "Title": "cover.png",
                        "Format": "PNG",
                        "Format_Compression": "Deflate",
                        "MuxingMode": "Attachment",
                        "Width": "1920",
                        "Height": "1080",
                        "DisplayAspectRatio": "1.778",
                        "PixelAspectRatio": "1.000",
                        "ColorSpace": "RGB",
                        "BitDepth": "8",
                        "Compression_Mode": "Lossless",
                        "StreamSize": "3900000",
                    },
                ]
            }
        }
        text = format_mediainfo_from_cli_json(data, Path(r"C:\x\Serie.S06E01.mkv"))
        expected = [
            "ID Único                                 : 106609322554357393136610335817151446040 "
            "(0x5034356B1FA8A8517B6B28A2ECC27C18)",
            "Versão do Formato                        : Version 4",
            "Tamanho do arquivo                       : 1.03 GiB",
            "Duração                                  : 42 min 5s",
            "Taxa de Bits Total                       : 3 507 kb/s",
            "Taxa de quadros                          : 23.976 FPS",
            "Data de gravação                         : 2014",
            "Capa                                     : Yes",
            "Tipo de capa                             : Capa",
            "MIME da capa                             : image/png",
            "ErrorDetectionType                       : Per level 1",
            "Anexos                                   : cover.png",
            "EPISODE_ID                               : 1",
            "SEASON_NUMBER                            : 6",
            "SHOW                                     : Chicago P.D.",
            "Formato/Informações                      : Advanced Video Codec",
            "Perfil do Formato                        : High@L4",
            "Conf. do Formato                         : CABAC / 4 Ref Frames",
            "Conf do Formato, CABAC                   : Sim",
            "Conf do Formato, Quadros de Ref.         : 4 quadros",
            "Taxa de bits                             : 2 157 kb/s",
            "Proporção da imagem                      : 16:9",
            "Taxa de quadros                          : 23.976 (24000/1001) FPS",
            "Bits/(Pixels*Quadros)                    : 0.043",
            "Tamanho do Fluxo                         : 649 MiB (62%)",
            "Biblioteca usada                         : AVC Coding",
            "Gama de cores                            : Limited",
            "VENDOR_ID                                : [0][0][0][0]",
            "Formato/Informações                      : Enhanced AC-3",
            "Nome Comercial                           : Dolby Digital Plus",
            "Modo da taxa de bits                     : Constante",
            "Nº de canais                             : 6 canais",
            "Disposição dos canais                    : L R C LFE Ls Rs",
            "Taxa de amostragem                       : 48.0 kHz",
            "Taxa de quadros                          : 31.250 FPS (1536 SPF)",
            "Modo de compressão                       : Com perdas",
            "Tamanho do Fluxo                         : 193 MiB (18%)",
            "Idioma                                   : Inglês",
            "Tipo de serviço                          : Complete Main",
            "Normalização de diálogo                  : -23 dB",
            "compr                                    : -0.28 dB",
            "dmixmod                                  : Lo/Ro",
            "ltrtcmixlev                              : -3.0 dB",
            "Normalização de diálogo, média           : -23 dB",
            "Normalização de diálogo, mínimo          : -23 dB",
            "Normalização de diálogo, máximo          : -23 dB",
            "Duração                                  : 39 min 15s",
            "Tipo                                     : Capa",
            "Compressão                               : Deflate",
            "Modo de Multiplexação                    : Attachment",
            "Tamanho do Fluxo                         : 3.72 MiB (0%)",
        ]
        for line in expected:
            self.assertIn(line, text)
        # campos internos do E-AC-3 não aparecem no relatório padrão
        self.assertNotIn("bsid", text)
        self.assertNotIn("acmod", text)
        self.assertNotIn("lfeon", text)
        # ordem das seções igual ao MediaInfo
        order = [text.index(h) for h in ("Geral", "Vídeo", "Áudio", "Texto", "Imagem")]
        self.assertEqual(order, sorted(order))

    def test_cli_check_disabled_value(self):
        self.assertIsNone(find_mediainfo_cli("ffprobe"))

    def test_mediainfo_cli_embutido_ao_lado_do_executavel(self):
        import core.mediainfo as module

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "mediainfo" / "bin"
            bin_dir.mkdir(parents=True)
            exe = bin_dir / "MediaInfo.exe"
            exe.write_bytes(b"fake")
            with mock.patch.object(module.sys, "frozen", True, create=True), \
                 mock.patch.object(module.sys, "executable",
                                   str(root / "MediaReleaseManager.exe")), \
                 mock.patch.object(module.shutil, "which", return_value=None), \
                 mock.patch.object(module, "_cli_check", lambda p: True):
                found = find_mediainfo_cli("auto")
            self.assertTrue(found)
            # resolve() evita divergência de caminho curto (8.3) no Windows
            self.assertEqual(Path(found).resolve().parent, bin_dir.resolve())
            self.assertEqual(Path(found).name.lower(), "mediainfo.exe")

    def test_mkv_doctype_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "v.mkv"
            header = (b"\x1a\x45\xdf\xa3\x9f"
                      b"\x42\x82\x88matroska"
                      b"\x42\x87\x81\x04")
            path.write_bytes(header + b"\x00" * 20)
            self.assertEqual(mkv_doctype_version(path), 4)
            other = Path(tmp) / "x.mkv"
            other.write_bytes(b"nada aqui")
            self.assertIsNone(mkv_doctype_version(other))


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
