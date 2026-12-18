"""Geração de relatório MediaInfo no mesmo formato do programa MediaInfo.

Duas fontes de dados (em ordem de preferência):

1) **MediaInfo CLI** (`mediainfo --Output=JSON --Language=raw`): usa os dados
   reais do próprio MediaInfo e monta o texto no padrão pt-BR — o mesmo
   relatório que o programa MediaInfo exibe/copia (Geral / Vídeo / Áudio /
   Texto / Imagem).
2) **FFprobe** (fallback quando o MediaInfo CLI não está instalado): calcula
   os dados reais que o FFprobe não traz em MKV — tamanho/taxa de bits de cada
   faixa a partir dos pacotes, duração real da legenda (último evento), versão
   do Matroska (cabeçalho EBML) e CABAC/ref frames do H.264 (SPS/PPS) — para
   reproduzir os mesmos campos do MediaInfo.

Um bloco por arquivo — para um filme ou para todos os episódios da temporada.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
from functools import lru_cache
from pathlib import Path
from typing import Callable, Sequence

from utils.helpers import VIDEO_EXTENSIONS, app_data_dir, hidden_process_kwargs
from utils.logger import get_logger
from utils.validators import lang_display_name

log = get_logger("mediainfo")

LABEL_WIDTH = 41

_V_CODEC = {
    "h264": ("AVC", "V_MPEG4/ISO/AVC"),
    "hevc": ("HEVC", "V_MPEGH/ISO/HEVC"),
    "h265": ("HEVC", "V_MPEGH/ISO/HEVC"),
    "mpeg4": ("MPEG-4 Visual", "V_MPEG4/ISO/ASP"),
    "mpeg2video": ("MPEG Video", "V_MPEG2"),
    "vp9": ("VP9", "V_VP9"),
    "vp8": ("VP8", "V_VP8"),
    "av1": ("AV1", "V_AV1"),
    "vc1": ("VC-1", "V_MS/VFW/FOURCC"),
}
_V_INFO = {
    "h264": "Advanced Video Codec",
    "hevc": "High Efficiency Video Coding",
    "h265": "High Efficiency Video Coding",
    "mpeg4": "MPEG-4 Visual",
    "mpeg2video": "MPEG Video",
    "vp9": "VP9",
    "vp8": "VP8",
    "av1": "AOMedia Video 1",
    "vc1": "VC-1",
}
_A_CODEC = {
    "eac3": ("E-AC-3", "Enhanced AC-3", "A_EAC3", "Dolby Digital Plus"),
    "ac3": ("AC-3", "Audio Coding 3", "A_AC3", "Dolby Digital"),
    "aac": ("AAC", "Advanced Audio Codec", "A_AAC", "AAC"),
    "dts": ("DTS", "Digital Theater Systems", "A_DTS", "DTS"),
    "truehd": ("MLP FBA", "Meridian Lossless Packing FBA", "A_TRUEHD", "Dolby TrueHD"),
    "flac": ("FLAC", "Free Lossless Audio Codec", "A_FLAC", "FLAC"),
    "opus": ("Opus", "Opus", "A_OPUS", "Opus"),
    "vorbis": ("Vorbis", "Vorbis", "A_VORBIS", "Vorbis"),
    "mp3": ("MPEG Audio", "MPEG Audio", "A_MPEG/L3", "MP3"),
    "mp2": ("MPEG Audio", "MPEG Audio", "A_MPEG/L2", "MP2"),
}
_V_INFO_BY_FORMAT = {
    "AVC": "Advanced Video Codec",
    "HEVC": "High Efficiency Video Coding",
    "MPEG Video": "MPEG Video",
    "MPEG-4 Visual": "MPEG-4 Visual",
    "VC-1": "VC-1",
    "VP9": "VP9",
    "VP8": "VP8",
    "AV1": "AOMedia Video 1",
}
_A_INFO = {
    "E-AC-3": "Enhanced AC-3",
    "AC-3": "Audio Coding 3",
    "AAC": "Advanced Audio Codec",
    "DTS": "Digital Theater Systems",
    "MLP FBA": "Meridian Lossless Packing FBA",
    "FLAC": "Free Lossless Audio Codec",
    "Opus": "Opus",
    "Vorbis": "Vorbis",
    "MPEG Audio": "MPEG Audio",
    "PCM": "Pulse Code Modulation",
}
_S_CODEC = {
    "subrip": ("UTF-8", "S_TEXT/UTF8", "UTF-8 Plain Text"),
    "srt": ("UTF-8", "S_TEXT/UTF8", "UTF-8 Plain Text"),
    "ass": ("ASS", "S_TEXT/ASS", "Advanced Sub Station Alpha"),
    "ssa": ("SSA", "S_TEXT/SSA", "Sub Station Alpha"),
    "webvtt": ("WebVTT", "S_TEXT/WEBVTT", "WebVTT"),
    "hdmv_pgs_subtitle": ("PGS", "S_HDMV/PGS", "Picture based subtitle format"),
    "dvd_subtitle": ("VobSub", "S_VOBSUB", "DVD subtitles"),
    "mov_text": ("UTF-8", "S_TEXT/UTF8", "UTF-8 Plain Text"),
}
_T_INFO_BY_CODEC_ID = {
    "S_TEXT/UTF8": "UTF-8 Plain Text",
    "S_TEXT/ASS": "Advanced Sub Station Alpha",
    "S_TEXT/SSA": "Sub Station Alpha",
    "S_TEXT/WEBVTT": "WebVTT",
    "S_HDMV/PGS": "Picture based subtitle format",
    "S_VOBSUB": "DVD subtitles",
}
_I_INFO = {
    "png": "Portable Network Graphic",
    "PNG": "Portable Network Graphic",
    "mjpeg": "JPEG",
    "JPEG": "JPEG",
    "webp": "WebP",
    "WebP": "WebP",
}
_FORMAT_NAMES = {
    "matroska": "Matroska",
    "webm": "WebM",
    "mp4": "MPEG-4",
    "mov": "QuickTime",
    "avi": "AVI",
    "mpegts": "MPEG-TS",
    "mpeg": "MPEG-PS",
    "flv": "Flash Video",
    "asf": "Windows Media",
    "ogg": "Ogg",
}
_PRIMARIES = {
    "bt709": "BT.709", "bt470bg": "BT.601 PAL", "bt470m": "BT.470 System M",
    "smpte170m": "BT.601 NTSC", "bt2020": "BT.2020", "smpte2084": "PQ",
    "arib-std-b67": "HLG", "bt2020nc": "BT.2020", "bt2020c": "BT.2020",
}
_CHANNEL_LAYOUT = {
    "mono": "M",
    "stereo": "L R",
    "2.1": "L R LFE",
    "3.0": "L R C",
    "4.0": "L R C Cs",
    "5.0": "L R C Ls Rs",
    "5.1": "L R C LFE Ls Rs",
    "5.1(side)": "L R C LFE Ls Rs",
    "6.1": "L R C LFE Ls Rs Cs",
    "7.1": "L R C LFE Ls Rs Lb Rb",
}
_SAMPLE_FMT_BITS = {"u8": 8, "s16": 16, "s32": 32, "flt": 32, "dbl": 64,
                    "s64": 64, "u8p": 8, "s16p": 16, "s32p": 32, "fltp": 32,
                    "dblp": 64, "s64p": 64}
# Amostras por quadro de cada codec (para a linha "Taxa de quadros" do áudio).
_SPF_BY_CODEC = {
    "eac3": 1536, "ac3": 1536, "aac": 1024, "mp3": 1152, "mp2": 1152,
    "dts": 512, "truehd": 40, "opus": 960, "vorbis": 1024,
}
_RATE_MODE = {"CBR": "Constante", "VBR": "Variável"}
_FRAME_RATE_MODE = {"CFR": "Constante", "VFR": "Variável"}
_COMPRESSION_MODE = {"Lossy": "Com perdas", "Lossless": "Sem perdas"}
_SCAN_TYPE = {
    "Progressive": "Progressivo",
    "Interlaced": "Entrelaçado",
    "MBAFF": "Entrelaçado (MBAFF)",
    "progressive": "Progressivo",
    "tt": "Entrelaçado (Top Field First)",
    "bb": "Entrelaçado (Bottom Field First)",
}
_SERVICE_KIND = {
    "CM": "Complete Main",
    "HI": "Hearing Impaired",
    "VI": "Visually Impaired",
}
_COVER_TYPE = {"Cover": "Capa"}
# Proporções mais comuns (o MediaInfo exibe 16:9, 2.35:1, etc.).
_KNOWN_DAR = [
    ((16, 9), "16:9"), ((4, 3), "4:3"), ((3, 2), "3:2"), ((5, 4), "5:4"),
    ((21, 9), "21:9"), ((1, 1), "1:1"), ((2.35, 1), "2.35:1"),
    ((2.39, 1), "2.39:1"), ((2.4, 1), "2.40:1"), ((1.85, 1), "1.85:1"),
    ((2.2, 1), "2.2:1"),
]
_EXTRA_LABELS = {"Attachments": "Anexos"}
_AUDIO_EXTRA_LABELS = {
    "dialnorm": "Normalização de diálogo",
    "dialnorm_Average": "Normalização de diálogo, média",
    "dialnorm_Minimum": "Normalização de diálogo, mínimo",
    "dialnorm_Maximum": "Normalização de diálogo, máximo",
}
_AUDIO_EXTRA_UNITS = {
    "dialnorm": "dB", "compr": "dB", "ltrtcmixlev": "dB", "ltrtsurmixlev": "dB",
    "lorocmixlev": "dB", "lorosurmixlev": "dB",
    "dialnorm_Average": "dB", "dialnorm_Minimum": "dB", "dialnorm_Maximum": "dB",
}
# Chaves internas do E-AC-3 que o MediaInfo não mostra no relatório padrão.
_AUDIO_EXTRA_HIDDEN = {
    "bsid", "acmod", "lfeon", "dialnorm_Count", "format_AdditionalFeatures",
    "StreamSize", "SamplesPerFrame",
}


# ------------------------------------------------------------- números/texto
def _spaced_int(value: float) -> str:
    return f"{int(round(value)):,}".replace(",", " ")


def format_duration(seconds: float | None) -> str:
    """2582.6 -> '43 min 2s'; 5400 -> '1 h 30 min'. Trunca como o MediaInfo."""
    if seconds is None or float(seconds) <= 0:
        return ""
    total = int(float(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours} h {minutes:02d} min" if minutes else f"{hours} h"
    if minutes:
        return f"{minutes} min {secs}s" if secs else f"{minutes} min"
    return f"{secs}s"


def format_size(num_bytes: float | None) -> str:
    """Tamanho no padrão do MediaInfo: 3 algarismos significativos.

    425721856 -> '406 MiB'; 4101755 -> '3.91 MiB'; 1058013184 -> '1 009 MiB'.
    """
    if num_bytes is None or float(num_bytes) <= 0:
        return ""
    units = ["Bytes", "KiB", "MiB", "GiB", "TiB"]
    value = float(num_bytes)
    idx = 0
    while value >= 1024 and idx < len(units) - 1:
        value /= 1024.0
        idx += 1
    if idx == 0:
        return f"{int(round(value))} Bytes"
    if value >= 100:
        text = f"{value:.0f}"
        if len(text) > 3:
            text = _spaced_int(float(text))
    elif value >= 10:
        text = f"{value:.1f}"
    else:
        text = f"{value:.2f}"
    return f"{text} {units[idx]}"


def format_bitrate(bps: float | None) -> str:
    if bps is None or float(bps) <= 0:
        return ""
    value = float(bps)
    if value >= 1000:
        return f"{_spaced_int(value / 1000.0)} kb/s"
    return f"{int(round(value))} b/s"


def _parse_fraction(value: str | None) -> tuple[float | None, str]:
    if not value or value in ("0/0", "N/A"):
        return None, ""
    if "/" in value:
        num, _, den = value.partition("/")
        try:
            n, d = float(num), float(den)
        except ValueError:
            return None, ""
        if not d:
            return None, ""
        return n / d, f"{num}/{den}"
    try:
        return float(value), ""
    except ValueError:
        return None, ""


def format_fps(value: str | None) -> str:
    fps, frac = _parse_fraction(value)
    if fps is None or fps <= 0:
        return ""
    if frac and abs(fps - round(fps)) > 1e-6:
        text = f"{fps:.3f}".rstrip("0").rstrip(".")
        return f"{text} ({frac}) FPS"
    if abs(fps - round(fps)) > 1e-6:
        return f"{fps:.3f} FPS"
    return f"{int(round(fps))} FPS"


def format_fps_plain(value: str | None) -> str:
    """FPS sem a fração entre parênteses (é como o MediaInfo mostra no Geral)."""
    fps, _ = _parse_fraction(value)
    if fps is None or fps <= 0:
        return ""
    if abs(fps - round(fps)) > 1e-6:
        text = f"{fps:.3f}".rstrip("0").rstrip(".")
        return f"{text} FPS"
    return f"{int(round(fps))} FPS"


def _parse_duration_tag(value: str | None) -> float | None:
    """Converte tags do Matroska ('HH:MM:SS.nnn' ou segundos)."""
    if not value:
        return None
    raw = str(value).strip()
    if ":" in raw:
        parts = raw.split(":")
        try:
            nums = [float(p) for p in parts]
        except ValueError:
            return None
        if len(nums) == 3:
            return nums[0] * 3600 + nums[1] * 60 + nums[2]
        if len(nums) == 2:
            return nums[0] * 60 + nums[1]
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _t(tags: dict | None, *names: str) -> str | None:
    if not tags:
        return None
    lower = {str(k).lower(): v for k, v in tags.items()}
    for name in names:
        value = lower.get(name.lower())
        if value not in (None, ""):
            return str(value)
    return None


def _fnum(value: object) -> float | None:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _yes_no(value: object) -> str:
    return "Sim" if str(value).strip().lower() in ("yes", "1", "true") else "Não"


def _simplify_ratio(width: int | None, height: int | None, dar: str | None) -> str:
    if width and height:
        g = math.gcd(int(width), int(height))
        a, b = int(width) // g, int(height) // g
        if max(a, b) <= 100:
            return f"{a}:{b}"
    if dar and dar not in ("0:1", "N/A"):
        return dar.replace(":", ":")
    return ""


def _level_text(profile: str | None, level: object) -> str:
    try:
        lv = int(level)
    except (TypeError, ValueError):
        lv = 0
    prof = (profile or "").strip()
    if lv > 0 and lv < 999:
        lv_txt = f"L{lv // 10}.{lv % 10}" if lv >= 10 and lv % 10 else f"L{lv / 10:g}"
        return f"{prof}@{lv_txt}" if prof else lv_txt
    return prof


def _chroma_subsampling(pix_fmt: str | None) -> str:
    p = (pix_fmt or "").lower()
    if p.startswith("yuv"):
        if "420" in p:
            return "4:2:0"
        if "422" in p:
            return "4:2:2"
        if "444" in p:
            return "4:4:4"
        if "411" in p:
            return "4:1:1"
    return ""


def _bit_depth(stream: dict) -> int | None:
    for key in ("bits_per_raw_sample", "bits_per_sample"):
        val = stream.get(key)
        if str(val or "").isdigit() and int(val) > 0:
            return int(val)
    pix = str(stream.get("pix_fmt") or "")
    if "10" in pix:
        return 10
    if "12" in pix:
        return 12
    if pix:
        return 8
    fmt = str(stream.get("sample_fmt") or "")
    if fmt:
        for suffix in ("p",):
            if fmt.endswith(suffix):
                fmt = fmt[:-1]
        return _SAMPLE_FMT_BITS.get(fmt)
    return None


def _section(title: str, fields: list[tuple[str, str]]) -> str:
    lines = [title]
    for label, value in fields:
        if value is None or str(value) == "":
            continue
        lines.append(f"{label:<{LABEL_WIDTH}}: {value}")
    return "\n".join(lines)


def _true_false(flag: object) -> str:
    return "Sim" if int(flag or 0) == 1 else "Não"


# ------------------------------------------------------------- MediaInfo CLI
@lru_cache(maxsize=16)
def _cli_check(exe: str) -> bool:
    """Confirma que o executável é o MediaInfo de linha de comando (não a GUI)."""
    try:
        proc = subprocess.run(
            [exe, "--Version"], capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=10, **hidden_process_kwargs(),
        )
        text = (proc.stdout or "") + (proc.stderr or "")
        return "command line" in text.lower()
    except (OSError, subprocess.SubprocessError):
        return False


def _find_mediainfo_cli(configured: str | None = None) -> str | None:
    """Localiza o MediaInfo CLI: caminho configurado, PATH ou pasta embutida.

    Valores "ffprobe", "none" ou "off" forçam o uso do FFprobe.
    """
    candidates: list[str] = []
    value = str(configured or "").strip()
    if value.lower() in ("ffprobe", "none", "off", "desativado"):
        return None
    if value and value.lower() not in ("mediainfo", "auto"):
        resolved = value if os.path.isfile(value) else shutil.which(value)
        if resolved:
            candidates.append(resolved)
    names = ["mediainfo", "mediainfo-cli"]
    if os.name == "nt":
        names = ["mediainfo", "mediainfo-cli", "mediainfo.exe", "mediainfo-cli.exe"]
    for name in names:
        found = shutil.which(name)
        if found:
            candidates.append(found)
    dirs = [app_data_dir() / "mediainfo" / "bin"]
    if getattr(sys, "frozen", False):
        dirs.append(Path(sys.executable).resolve().parent / "mediainfo" / "bin")
    for folder in dirs:
        for name in ("mediainfo.exe", "mediainfo", "Mediainfo", "MediaInfo.exe"):
            candidate = folder / name
            if candidate.is_file():
                candidates.append(str(candidate))
    seen: set[str] = set()
    for candidate in candidates:
        key = candidate.lower()
        if key in seen:
            continue
        seen.add(key)
        if _cli_check(candidate):
            return candidate
    return None


def find_mediainfo_cli(configured: str | None = None) -> str | None:
    """API pública: devolve o caminho do MediaInfo CLI ou None."""
    return _find_mediainfo_cli(configured or None)


def _mediainfo_cli_json(exe: str, path: Path, timeout: int = 300) -> dict:
    """Executa o MediaInfo CLI e devolve o JSON com as chaves internas (raw)."""
    cmd = [exe, "--Output=JSON", "--Language=raw", str(path)]
    proc = subprocess.run(
        cmd, capture_output=True, timeout=timeout, **hidden_process_kwargs(),
    )
    if proc.returncode != 0:
        stderr = (proc.stderr or b"").decode("utf-8", errors="replace")
        raise RuntimeError((stderr or "mediainfo falhou").strip()[:300])
    raw = proc.stdout or b""
    text = ""
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    text = text.strip()
    if not text:
        raise RuntimeError("MediaInfo não retornou dados do arquivo.")
    data = json.loads(text)
    if not isinstance(data, dict) or not (data.get("media") or {}).get("track"):
        raise RuntimeError("Saída do MediaInfo inválida.")
    return data


def _cli_fps_text(track: dict, with_fraction: bool = False) -> str:
    fps = str(track.get("FrameRate") or "").strip()
    if not fps:
        return ""
    num = str(track.get("FrameRate_Num") or "").strip()
    den = str(track.get("FrameRate_Den") or "").strip()
    if with_fraction and num and den and den != "1":
        return f"{fps} ({num}/{den}) FPS"
    return f"{fps} FPS"


def _cli_dar_text(track: dict) -> str:
    width = _fnum(track.get("Width"))
    height = _fnum(track.get("Height"))
    par = _fnum(track.get("PixelAspectRatio")) or 1.0
    ratio = None
    if width and height and width > 0 and height > 0:
        ratio = (width * par) / height
    else:
        ratio = _fnum(track.get("DisplayAspectRatio"))
    if not ratio:
        return ""
    for (a, b), label in _KNOWN_DAR:
        if abs(ratio - (a / b)) < 0.01:
            return label
    return f"{ratio:.2f}:1"


def _cli_percent(stream_size: float | None, container_size: float | None) -> str:
    if not stream_size or not container_size:
        return ""
    return f"{stream_size / container_size * 100:.0f}%"


def _cli_general_fields(track: dict, path: Path) -> list[tuple[str, str]]:
    g: list[tuple[str, str]] = []
    uid = str(track.get("UniqueID") or "").strip()
    if uid.isdigit():
        g.append(("ID Único", f"{uid} (0x{int(uid):X})"))
    g.append(("Nome completo", str(path)))
    g.append(("Formato", str(track.get("Format") or "")))
    version = str(track.get("Format_Version") or "").strip()
    if version:
        g.append(("Versão do Formato", f"Version {version}"))
    size = _fnum(track.get("FileSize"))
    if size:
        g.append(("Tamanho do arquivo", format_size(size)))
    duration = _fnum(track.get("Duration"))
    if duration:
        g.append(("Duração", format_duration(duration)))
    rate_mode = str(track.get("OverallBitRate_Mode") or "").strip()
    if rate_mode:
        g.append(("Modo da taxa de bits total", _RATE_MODE.get(rate_mode, rate_mode)))
    bitrate = _fnum(track.get("OverallBitRate"))
    if bitrate:
        g.append(("Taxa de Bits Total", format_bitrate(bitrate)))
    fps = _cli_fps_text(track)
    if fps:
        g.append(("Taxa de quadros", fps))
    g.append(("Título", str(track.get("Title") or "")))
    g.append(("Gênero", str(track.get("Genre") or "")))
    g.append(("Descrição", str(track.get("Description") or "")))
    g.append(("Data de gravação", str(track.get("Recorded_Date") or "")))
    g.append(("Data de codificação", str(track.get("Encoded_Date") or "")))
    g.append(("Programa usado", str(track.get("Encoded_Application") or "")))
    g.append(("Biblioteca usada", str(track.get("Encoded_Library") or "")))
    cover = str(track.get("Cover") or "").strip()
    if cover:
        g.append(("Capa", cover))
    g.append(("Descrição da capa", str(track.get("Cover_Description") or "")))
    cover_type = str(track.get("Cover_Type") or "").strip()
    if cover_type:
        g.append(("Tipo de capa", _COVER_TYPE.get(cover_type, cover_type)))
    g.append(("MIME da capa", str(track.get("Cover_Mime") or "")))
    for key, value in (track.get("extra") or {}).items():
        g.append((_EXTRA_LABELS.get(str(key), str(key)), str(value)))
    return g


def _cli_video_fields(track: dict, container_size: float | None) -> list[tuple[str, str]]:
    v: list[tuple[str, str]] = []
    v.append(("ID", str(track.get("ID") or "")))
    fmt = str(track.get("Format") or "")
    v.append(("Formato", fmt))
    info = (str(track.get("Format_Info") or "").strip()
            or _V_INFO_BY_FORMAT.get(fmt, ""))
    v.append(("Formato/Informações", info))
    profile = str(track.get("Format_Profile") or "").strip()
    level = str(track.get("Format_Level") or "").strip()
    if profile and level:
        profile_text = f"{profile}@L{level}"
    else:
        profile_text = profile
    v.append(("Perfil do Formato", profile_text))
    cabac = str(track.get("Format_Settings_CABAC") or "").strip()
    refs = str(track.get("Format_Settings_RefFrames") or "").strip()
    settings: list[str] = []
    if cabac:
        settings.append("CABAC" if cabac.lower() == "yes" else "CAVLC")
    if refs:
        settings.append(f"{refs} Ref Frames")
    if settings:
        v.append(("Conf. do Formato", " / ".join(settings)))
    if cabac:
        v.append(("Conf do Formato, CABAC", _yes_no(cabac)))
    if refs:
        v.append(("Conf do Formato, Quadros de Ref.", f"{refs} quadros"))
    v.append(("ID do Codec", str(track.get("CodecID") or "")))
    v.append(("ID do Codec/Informações", str(track.get("CodecID_Info") or "")))
    duration = _fnum(track.get("Duration"))
    if duration:
        v.append(("Duração", format_duration(duration)))
    bitrate = _fnum(track.get("BitRate"))
    nominal = _fnum(track.get("BitRate_Nominal"))
    if bitrate:
        v.append(("Taxa de bits", format_bitrate(bitrate)))
    if nominal:
        v.append(("Taxa de bits nominal", format_bitrate(nominal)))
    width, height = _fnum(track.get("Width")), _fnum(track.get("Height"))
    if width:
        v.append(("Largura", f"{_spaced_int(width)} pixels"))
    if height:
        v.append(("Altura", f"{_spaced_int(height)} pixels"))
    dar = _cli_dar_text(track)
    if dar:
        v.append(("Proporção da imagem", dar))
    mode = str(track.get("FrameRate_Mode") or "").strip()
    if mode:
        v.append(("Modo de taxa de quadros", _FRAME_RATE_MODE.get(mode, mode)))
    fps_text = _cli_fps_text(track, with_fraction=True)
    if fps_text:
        v.append(("Taxa de quadros", fps_text))
    v.append(("Espaço de cores", str(track.get("ColorSpace") or "")))
    v.append(("Subamostragem de croma", str(track.get("ChromaSubsampling") or "")))
    depth = str(track.get("BitDepth") or "").strip()
    if depth:
        v.append(("Profundidade de bits", f"{depth} bits"))
    scan = str(track.get("ScanType") or "").strip()
    if scan:
        v.append(("Tipo de Scan", _SCAN_TYPE.get(scan, scan)))
    fps_value = _fnum(track.get("FrameRate"))
    rate_for_bits = bitrate or nominal
    if rate_for_bits and width and height and fps_value:
        v.append(("Bits/(Pixels*Quadros)",
                  f"{rate_for_bits / (width * height * fps_value):.3f}"))
    stream_size = _fnum(track.get("StreamSize"))
    if not stream_size and (bitrate or nominal) and duration:
        stream_size = (bitrate or nominal) * duration / 8.0
    if stream_size and container_size:
        v.append(("Tamanho do Fluxo",
                  f"{format_size(stream_size)} ({_cli_percent(stream_size, container_size)})"))
    v.append(("Biblioteca usada", str(track.get("Encoded_Library") or "")))
    if track.get("Encoded_Library_Settings"):
        v.append(("Configurações de codificação",
                  str(track.get("Encoded_Library_Settings"))))
    if track.get("Default") is not None:
        v.append(("Padrão", _yes_no(track.get("Default"))))
    if track.get("Forced") is not None:
        v.append(("Forçado", _yes_no(track.get("Forced"))))
    v.append(("Gama de cores", str(track.get("colour_range") or "")))
    v.append(("Cores primárias", str(track.get("colour_primaries") or "")))
    v.append(("Características de transferência",
              str(track.get("transfer_characteristics") or "")))
    v.append(("Coeficientes matriciais", str(track.get("matrix_coefficients") or "")))
    for key, value in (track.get("extra") or {}).items():
        v.append((str(key), str(value)))
    return v


def _audio_extra_value(key: str, value: object) -> str:
    text = str(value)
    unit = _AUDIO_EXTRA_UNITS.get(key)
    if unit and not text.lower().endswith(unit.lower()):
        text = f"{text} {unit}"
    return text


def _cli_audio_fields(track: dict, container_size: float | None) -> list[tuple[str, str]]:
    a: list[tuple[str, str]] = []
    a.append(("ID", str(track.get("ID") or "")))
    fmt = str(track.get("Format") or "")
    features = str(track.get("Format_AdditionalFeatures") or "").strip()
    fmt_text = f"{fmt} {features}" if features and not fmt.endswith(features) else fmt
    a.append(("Formato", fmt_text))
    info = str(track.get("Format_Info") or "").strip() or _A_INFO.get(fmt, "")
    a.append(("Formato/Informações", info))
    a.append(("Nome Comercial", str(track.get("Format_Commercial_IfAny") or "")))
    a.append(("ID do Codec", str(track.get("CodecID") or "")))
    duration = _fnum(track.get("Duration"))
    if duration:
        a.append(("Duração", format_duration(duration)))
    mode = str(track.get("BitRate_Mode") or "").strip()
    if mode:
        a.append(("Modo da taxa de bits", _RATE_MODE.get(mode, mode)))
    bitrate = _fnum(track.get("BitRate"))
    stream_size = _fnum(track.get("StreamSize"))
    if not bitrate and stream_size and duration:
        bitrate = stream_size * 8.0 / duration
    if bitrate:
        a.append(("Taxa de bits", format_bitrate(bitrate)))
    channels = str(track.get("Channels") or "").strip()
    if channels.isdigit():
        n = int(channels)
        a.append(("Nº de canais", "1 canal" if n == 1 else f"{n} canais"))
    a.append(("Disposição dos canais", str(track.get("ChannelLayout") or "")))
    sample_rate = _fnum(track.get("SamplingRate"))
    if sample_rate:
        a.append(("Taxa de amostragem", f"{sample_rate / 1000.0:.1f} kHz"))
    fps = str(track.get("FrameRate") or "").strip()
    spf = str(track.get("SamplesPerFrame") or "").strip()
    if fps:
        a.append(("Taxa de quadros", f"{fps} FPS ({spf} SPF)" if spf else f"{fps} FPS"))
    depth = str(track.get("BitDepth") or "").strip()
    if depth:
        a.append(("Profundidade de bits", f"{depth} bits"))
    compression = str(track.get("Compression_Mode") or "").strip()
    if compression:
        a.append(("Modo de compressão", _COMPRESSION_MODE.get(compression, compression)))
    if not stream_size and bitrate and duration:
        stream_size = bitrate * duration / 8.0
    if stream_size and container_size:
        a.append(("Tamanho do Fluxo",
                  f"{format_size(stream_size)} ({_cli_percent(stream_size, container_size)})"))
    a.append(("Título", str(track.get("Title") or "")))
    a.append(("Biblioteca usada", str(track.get("Encoded_Library") or "")))
    lang = str(track.get("Language") or "").strip()
    if lang:
        a.append(("Idioma", lang_display_name(lang)))
    service = str(track.get("ServiceKind") or "").strip()
    if service:
        a.append(("Tipo de serviço", _SERVICE_KIND.get(service, service)))
    if track.get("Default") is not None:
        a.append(("Padrão", _yes_no(track.get("Default"))))
    if track.get("Forced") is not None:
        a.append(("Forçado", _yes_no(track.get("Forced"))))
    extra = dict(track.get("extra") or {})
    if "dialnorm_Average" in extra and "dialnorm_Maximum" not in extra:
        # o JSON raw omite o máximo quando todos os quadros têm o mesmo valor
        extra["dialnorm_Maximum"] = extra.get("dialnorm_Minimum", extra["dialnorm_Average"])
    for key, value in extra.items():
        if str(key) in _AUDIO_EXTRA_HIDDEN:
            continue
        label = _AUDIO_EXTRA_LABELS.get(str(key), str(key))
        a.append((label, _audio_extra_value(str(key), value)))
    return a


def _cli_text_fields(track: dict) -> list[tuple[str, str]]:
    s: list[tuple[str, str]] = []
    s.append(("ID", str(track.get("ID") or "")))
    s.append(("Formato", str(track.get("Format") or "")))
    codec_id = str(track.get("CodecID") or "").strip()
    s.append(("ID do Codec", codec_id))
    info = str(track.get("CodecID_Info") or "").strip() or _T_INFO_BY_CODEC_ID.get(codec_id, "")
    s.append(("ID do Codec/Informações", info))
    duration = _fnum(track.get("Duration"))
    if duration:
        s.append(("Duração", format_duration(duration)))
    s.append(("Título", str(track.get("Title") or "")))
    s.append(("Biblioteca usada", str(track.get("Encoded_Library") or "")))
    lang = str(track.get("Language") or "").strip()
    if lang:
        s.append(("Idioma", lang_display_name(lang)))
    if track.get("Default") is not None:
        s.append(("Padrão", _yes_no(track.get("Default"))))
    if track.get("Forced") is not None:
        s.append(("Forçado", _yes_no(track.get("Forced"))))
    return s


def _cli_image_fields(track: dict, container_size: float | None) -> list[tuple[str, str]]:
    i: list[tuple[str, str]] = []
    itype = str(track.get("Type") or "").strip()
    if itype:
        i.append(("Tipo", _COVER_TYPE.get(itype, itype)))
    i.append(("Título", str(track.get("Title") or "")))
    fmt = str(track.get("Format") or "")
    i.append(("Formato", fmt))
    info = str(track.get("Format_Info") or "").strip() or _I_INFO.get(fmt, "")
    i.append(("Formato/Informações", info))
    i.append(("Compressão", str(track.get("Format_Compression") or "")))
    i.append(("Conf. do Formato", str(track.get("Format_Settings") or "")))
    i.append(("Modo de Multiplexação", str(track.get("MuxingMode") or "")))
    width, height = _fnum(track.get("Width")), _fnum(track.get("Height"))
    if width:
        i.append(("Largura", f"{_spaced_int(width)} pixels"))
    if height:
        i.append(("Altura", f"{_spaced_int(height)} pixels"))
    dar = _cli_dar_text(track)
    if dar:
        i.append(("Proporção da imagem", dar))
    i.append(("Espaço de cores", str(track.get("ColorSpace") or "")))
    depth = str(track.get("BitDepth") or "").strip()
    if depth:
        i.append(("Profundidade de bits", f"{depth} bits"))
    compression = str(track.get("Compression_Mode") or "").strip()
    if compression:
        i.append(("Modo de compressão", _COMPRESSION_MODE.get(compression, compression)))
    stream_size = _fnum(track.get("StreamSize"))
    if stream_size and container_size:
        i.append(("Tamanho do Fluxo",
                  f"{format_size(stream_size)} ({_cli_percent(stream_size, container_size)})"))
    return i


def format_mediainfo_from_cli_json(data: dict, path: str | Path) -> str:
    """Monta o relatório pt-BR (igual ao programa MediaInfo) a partir do JSON raw."""
    path = Path(path)
    tracks = ((data.get("media") or {}).get("track")) or []
    by_type: dict[str, list[dict]] = {}
    for track in tracks:
        by_type.setdefault(str(track.get("@type") or ""), []).append(track)
    container_size = None
    for general in by_type.get("General", []):
        container_size = _fnum(general.get("FileSize"))
    sections: list[str] = []
    for general in by_type.get("General", []):
        sections.append(_section("Geral", _cli_general_fields(general, path)))
    groups = [
        ("Video", "Vídeo", lambda tr: _cli_video_fields(tr, container_size)),
        ("Audio", "Áudio", lambda tr: _cli_audio_fields(tr, container_size)),
        ("Text", "Texto", lambda tr: _cli_text_fields(tr)),
        ("Image", "Imagem", lambda tr: _cli_image_fields(tr, container_size)),
    ]
    for key, title, builder in groups:
        items = by_type.get(key, [])
        for idx, track in enumerate(items, start=1):
            heading = title if len(items) == 1 else f"{title} #{idx}"
            sections.append(_section(heading, builder(track)))
    return "\n\n".join(sections)


def _build_mediainfo_with_cli(path: Path, exe: str) -> str:
    return format_mediainfo_from_cli_json(_mediainfo_cli_json(exe, path), path)


# ------------------------------------------------------------- MKV / SPS
def _read_vint(data: bytes, pos: int, keep_marker: bool = False) -> tuple[int | None, int]:
    """Lê um inteiro de tamanho variável (EBML). Devolve (valor, nova_posição)."""
    if pos >= len(data):
        return None, pos
    first = data[pos]
    mask = 0x80
    length = 1
    while length <= 8 and not (first & mask):
        mask >>= 1
        length += 1
    if length > 8 or pos + length > len(data):
        return None, pos
    value = first if keep_marker else (first & (mask - 1))
    for offset in range(1, length):
        value = (value << 8) | data[pos + offset]
    return value, pos + length


def mkv_doctype_version(path: str | Path) -> int | None:
    """Lê a versão do Matroska no cabeçalho EBML (normalmente 4)."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(8192)
    except OSError:
        return None
    if not head.startswith(b"\x1a\x45\xdf\xa3"):
        return None
    size, pos = _read_vint(head, 4)
    if size is None:
        return None
    end = min(pos + size, len(head))
    while pos < end:
        element_id, pos = _read_vint(head, pos, keep_marker=True)
        element_size, pos = _read_vint(head, pos)
        if element_id is None or element_size is None:
            return None
        if element_id == 0x4287 and element_size <= 8:
            return int.from_bytes(head[pos:pos + element_size], "big")
        pos += element_size
    return None


def _mkv_segment_uid(path: Path) -> int | None:
    """Tenta ler o SegmentUID (16 bytes) do Matroska para o ID Único."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(2 * 1024 * 1024)
    except OSError:
        return None
    marker = b"\x73\xa4\x90"
    idx = head.find(marker)
    if idx < 0 or idx + 3 + 16 > len(head):
        return None
    return int.from_bytes(head[idx + 3: idx + 3 + 16], "big")


class _BitReader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def u(self, bits: int) -> int:
        value = 0
        for _ in range(bits):
            byte_index, bit_index = self.pos >> 3, 7 - (self.pos & 7)
            if byte_index >= len(self.data):
                raise ValueError("fim inesperado do bitstream")
            value = (value << 1) | ((self.data[byte_index] >> bit_index) & 1)
            self.pos += 1
        return value

    def ue(self) -> int:
        zeros = 0
        while self.u(1) == 0:
            zeros += 1
            if zeros > 31:
                raise ValueError("ue() inválido")
        return (1 << zeros) - 1 + (self.u(zeros) if zeros else 0)

    def se(self) -> int:
        code = self.ue()
        return (code + 1) // 2 if code % 2 else -(code // 2)


def _unescape_rbsp(payload: bytes) -> bytes:
    out = bytearray()
    zeros = 0
    for byte in payload:
        if zeros == 2 and byte == 3:
            zeros = 0
            continue
        out.append(byte)
        zeros = zeros + 1 if byte == 0 else 0
    return bytes(out)


def _skip_scaling_list(reader: _BitReader, size: int) -> None:
    last, nxt = 8, 8
    for _ in range(size):
        if nxt != 0:
            nxt = (last + reader.se() + 256) % 256
        last = last if nxt == 0 else nxt


_H264_HIGH_PROFILES = {100, 110, 122, 244, 44, 83, 86, 118, 128, 138, 139, 134, 135}


def _parse_h264_sps(nal: bytes) -> dict:
    reader = _BitReader(_unescape_rbsp(nal[1:]))
    profile_idc = reader.u(8)
    reader.u(8)  # constraint flags
    level_idc = reader.u(8)
    reader.ue()  # seq_parameter_set_id
    if profile_idc in _H264_HIGH_PROFILES:
        chroma_format = reader.ue()
        if chroma_format == 3:
            reader.u(1)
        reader.ue()  # bit_depth_luma_minus8
        reader.ue()  # bit_depth_chroma_minus8
        reader.u(1)
        if reader.u(1):
            count = 8 if chroma_format != 3 else 12
            for i in range(count):
                if reader.u(1):
                    _skip_scaling_list(reader, 16 if i < 6 else 64)
    reader.ue()  # log2_max_frame_num_minus4
    poc_type = reader.ue()
    if poc_type == 0:
        reader.ue()
    elif poc_type == 1:
        reader.u(1)
        reader.se()
        reader.se()
        for _ in range(reader.ue()):
            reader.se()
    max_refs = reader.ue()
    return {"profile_idc": profile_idc, "level_idc": level_idc, "refs": max_refs}


def _parse_h264_pps(nal: bytes) -> dict:
    reader = _BitReader(_unescape_rbsp(nal[1:]))
    reader.ue()  # pic_parameter_set_id
    reader.ue()  # seq_parameter_set_id
    return {"cabac": reader.u(1) == 1}


def _parse_annexb_params(data: bytes) -> dict | None:
    """Extrai CABAC/ref frames do SPS/PPS H.264 (formato Annex B)."""
    starts = [m.start() for m in re.finditer(b"\x00\x00\x01", data)]
    sps = pps = None
    for i, start in enumerate(starts):
        payload_start = start + 3
        if payload_start >= len(data):
            break
        nal_type = data[payload_start] & 0x1F
        end = starts[i + 1] if i + 1 < len(starts) else len(data)
        if nal_type == 7 and sps is None:
            sps = data[payload_start:end]
        elif nal_type == 8 and pps is None:
            pps = data[payload_start:end]
        if sps and pps:
            break
    if not sps:
        return None
    info: dict = {}
    try:
        info.update(_parse_h264_sps(sps))
    except (ValueError, IndexError):
        pass
    if pps:
        try:
            info.update(_parse_h264_pps(pps))
        except (ValueError, IndexError):
            pass
    return info or None


def probe_h264_params(path: str | Path, ffmpeg: str = "ffmpeg",
                      timeout: int = 60) -> dict | None:
    """Lê o primeiro quadro H.264 (sem recodificar) e extrai CABAC/ref frames."""
    cmd = [
        ffmpeg, "-v", "error", "-i", str(path), "-map", "0:v:0", "-c", "copy",
        "-bsf:v", "h264_mp4toannexb", "-frames:v", "1", "-f", "h264", "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout,
                              **hidden_process_kwargs())
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    return _parse_annexb_params(bytes(proc.stdout))


# ------------------------------------------------------------- FFprobe
def probe_stream_stats(
    path: str | Path, ffprobe: str = "ffprobe", timeout: int = 300,
) -> dict[int, dict]:
    """Soma o tamanho dos pacotes e o instante final de cada faixa (1 passada).

    É o que o FFprobe não informa em MKV: taxa de bits/tamanho real de cada
    faixa e o fim efetivo da legenda (duração real do último evento).
    """
    cmd = [
        ffprobe, "-v", "error", "-show_entries",
        "packet=stream_index,size,pts_time,duration_time",
        "-of", "compact=p=0", str(path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout,
                              **hidden_process_kwargs())
    except (OSError, subprocess.SubprocessError):
        return {}
    if proc.returncode != 0:
        return {}
    stats: dict[int, dict] = {}
    for line in (proc.stdout or "").splitlines():
        if not line.strip():
            continue
        fields: dict[str, str] = {}
        for part in line.split("|"):
            key, _, value = part.partition("=")
            fields[key.strip()] = value.strip()
        index_text = fields.get("stream_index", "")
        if not index_text.isdigit():
            continue
        index = int(index_text)
        entry = stats.setdefault(index, {"size": 0, "end": 0.0, "last_pts": 0.0})
        size_text = fields.get("size", "")
        if size_text.isdigit():
            entry["size"] += int(size_text)
        pts = _fnum(fields.get("pts_time"))
        if pts is not None:
            if pts > entry["last_pts"]:
                entry["last_pts"] = pts
            duration = _fnum(fields.get("duration_time")) or 0.0
            if pts + duration > entry["end"]:
                entry["end"] = pts + duration
    for entry in stats.values():
        if entry["end"] <= 0 and entry["last_pts"] > 0:
            entry["end"] = entry["last_pts"]
    return stats


def _ffprobe_dar(width: int | None, height: int | None, dar: str | None) -> str:
    if width and height and width > 0 and height > 0:
        ratio = float(width) / float(height)
        for (a, b), label in _KNOWN_DAR:
            if abs(ratio - (a / b)) < 0.01:
                return label
    if dar and dar not in ("0:1", "N/A"):
        return dar
    if width and height:
        g = math.gcd(int(width), int(height))
        return f"{int(width) // g}:{int(height) // g}"
    return ""


def format_mediainfo_from_data(
    data: dict,
    path: str | Path,
    *,
    stats: dict[int, dict] | None = None,
    h264: dict | None = None,
    mkv_version: int | None = None,
) -> str:
    """Converte o JSON do FFprobe em texto no formato do MediaInfo (pt-BR)."""
    path = Path(path)
    stats = stats or {}
    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    ftags = fmt.get("tags") or {}

    size = int(fmt.get("size") or 0)
    duration = _parse_duration_tag(fmt.get("duration"))
    overall_bitrate = float(fmt.get("bit_rate") or 0) or None

    video_streams = [s for s in streams if s.get("codec_type") == "video"
                     and not (s.get("disposition") or {}).get("attached_pic")]
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
    text_streams = [s for s in streams if s.get("codec_type") == "subtitle"]
    cover_streams = [s for s in streams if s.get("codec_type") == "video"
                     and (s.get("disposition") or {}).get("attached_pic")]

    fps_plain = format_fps_plain((video_streams[0].get("avg_frame_rate")
                                  or video_streams[0].get("r_frame_rate"))
                                 if video_streams else None)

    # ---- Geral
    uid = _mkv_segment_uid(path) if path.is_file() else None
    fmt_name = _FORMAT_NAMES.get(str(fmt.get("format_name", "")).split(",")[0].lower(),
                                 str(fmt.get("format_long_name") or fmt.get("format_name") or ""))
    g: list[tuple[str, str]] = []
    if uid is not None:
        g.append(("ID Único", f"{uid} (0x{uid:X})"))
    g.append(("Nome completo", str(path)))
    g.append(("Formato", fmt_name))
    if mkv_version:
        g.append(("Versão do Formato", f"Version {mkv_version}"))
    g.append(("Tamanho do arquivo", format_size(size)))
    g.append(("Duração", format_duration(duration)))
    g.append(("Taxa de Bits Total", format_bitrate(overall_bitrate)))
    g.append(("Taxa de quadros", fps_plain))
    g.append(("Título", _t(ftags, "title") or ""))
    g.append(("Gênero", _t(ftags, "genre") or ""))
    g.append(("Descrição", _t(ftags, "description") or ""))
    g.append(("Data de gravação", _t(ftags, "date", "year") or ""))
    g.append(("Programa usado", _t(ftags, "encoder", "writing_application") or ""))
    g.append(("Biblioteca usada", _t(ftags, "encoder") or ""))
    if cover_streams:
        cover = cover_streams[0]
        ctags = cover.get("tags") or {}
        cover_name = _t(ctags, "filename", "title") or "cover"
        g.append(("Capa", "Yes"))
        g.append(("Descrição da capa", cover_name))
        g.append(("Tipo de capa", "Capa"))
        g.append(("MIME da capa", _t(ctags, "mimetype") or ""))
        g.append(("Anexos", cover_name))
    known = {"title", "genre", "description", "date", "year", "encoder",
             "writing_application"}
    extra_tags = [(str(k), str(v)) for k, v in ftags.items()
                  if str(k).lower() not in known and v not in (None, "")]
    for key, value in sorted(extra_tags, key=lambda item: item[0].lower()):
        g.append((key, value))
    sections = [_section("Geral", g)]

    # ---- Vídeo
    for idx, stream in enumerate(video_streams, start=1):
        stream_index = int(stream.get("index", idx - 1))
        codec = str(stream.get("codec_name") or "")
        codec_fmt, codec_id = _V_CODEC.get(codec, (codec.upper(), ""))
        tags = stream.get("tags") or {}
        disp = stream.get("disposition") or {}
        width, height = stream.get("width"), stream.get("height")
        dur = _parse_duration_tag(stream.get("duration")) or _parse_duration_tag(_t(tags, "duration"))
        if dur is None:
            dur = duration
        st = stats.get(stream_index) or {}
        bit_rate = float(stream.get("bit_rate") or 0) or None
        if bit_rate is None:
            bps = _t(tags, "bps", "bps-eng")
            if bps and str(bps).isdigit():
                bit_rate = float(bps)
        if bit_rate is None and st.get("size") and dur:
            bit_rate = st["size"] * 8.0 / dur
        fps_val, _ = _parse_fraction(stream.get("avg_frame_rate") or stream.get("r_frame_rate"))
        r_fps, _ = _parse_fraction(stream.get("r_frame_rate"))
        avg_fps, _ = _parse_fraction(stream.get("avg_frame_rate"))
        fps_mode = ""
        if r_fps and avg_fps:
            fps_mode = "Constante" if abs(r_fps - avg_fps) < 0.01 else "Variável"

        v: list[tuple[str, str]] = [("ID", str(int(stream.get("index", idx - 1)) + 1))]
        v.append(("Formato", codec_fmt))
        v.append(("Formato/Informações",
                  _V_INFO.get(codec, str(stream.get("codec_long_name") or ""))))
        v.append(("Perfil do Formato",
                  _level_text(stream.get("profile"), stream.get("level"))))
        refs = (h264 or {}).get("refs") or stream.get("refs")
        try:
            refs = int(refs) if refs else 0
        except (TypeError, ValueError):
            refs = 0
        cabac = (h264 or {}).get("cabac")
        settings = []
        if cabac is not None:
            settings.append("CABAC" if cabac else "CAVLC")
        if refs:
            settings.append(f"{refs} Ref Frames")
        if settings:
            v.append(("Conf. do Formato", " / ".join(settings)))
        if cabac is not None:
            v.append(("Conf do Formato, CABAC", "Sim" if cabac else "Não"))
        if refs:
            v.append(("Conf do Formato, Quadros de Ref.", f"{refs} quadros"))
        v.append(("ID do Codec", codec_id))
        v.append(("Duração", format_duration(dur)))
        v.append(("Taxa de bits", format_bitrate(bit_rate)))
        v.append(("Largura", f"{_spaced_int(width)} pixels" if width else ""))
        v.append(("Altura", f"{_spaced_int(height)} pixels" if height else ""))
        v.append(("Proporção da imagem",
                  _ffprobe_dar(width, height, stream.get("display_aspect_ratio"))))
        v.append(("Modo de taxa de quadros", fps_mode))
        v.append(("Taxa de quadros",
                  format_fps(stream.get("avg_frame_rate") or stream.get("r_frame_rate"))))
        pix = str(stream.get("pix_fmt") or "")
        if pix:
            color_space = "YUV" if pix.startswith("yuv") else ("RGB" if pix.startswith("rgb") else pix)
            v.append(("Espaço de cores", color_space))
        v.append(("Subamostragem de croma", _chroma_subsampling(pix)))
        depth = _bit_depth(stream)
        v.append(("Profundidade de bits", f"{depth} bits" if depth else ""))
        field_order = str(stream.get("field_order") or "")
        scan = _SCAN_TYPE.get(field_order, field_order)
        v.append(("Tipo de Scan", scan))
        if bit_rate and width and height and fps_val:
            v.append(("Bits/(Pixels*Quadros)",
                      f"{bit_rate / (width * height * fps_val):.3f}"))
        stream_size = st.get("size") or None
        if not stream_size and bit_rate and dur:
            stream_size = bit_rate * dur / 8.0
        if stream_size and size:
            pct = stream_size / size * 100.0
            v.append(("Tamanho do Fluxo", f"{format_size(stream_size)} ({pct:.0f}%)"))
        v.append(("Biblioteca usada", _t(tags, "encoder") or ""))
        v.append(("Padrão", _true_false(disp.get("default"))))
        v.append(("Forçado", _true_false(disp.get("forced"))))
        color_range = str(stream.get("color_range") or "")
        v.append(("Gama de cores", {"tv": "Limited", "pc": "Full"}.get(color_range, color_range)))
        v.append(("Cores primárias",
                  _PRIMARIES.get(str(stream.get("color_primaries") or "").lower(),
                                 str(stream.get("color_primaries") or ""))))
        v.append(("Características de transferência",
                  _PRIMARIES.get(str(stream.get("color_transfer") or "").lower(),
                                 str(stream.get("color_transfer") or ""))))
        v.append(("Coeficientes matriciais",
                  _PRIMARIES.get(str(stream.get("color_space") or "").lower(),
                                 str(stream.get("color_space") or ""))))
        v.append(("VENDOR_ID", _t(tags, "vendor_id") or ""))
        heading = "Vídeo" if len(video_streams) == 1 else f"Vídeo #{idx}"
        sections.append(_section(heading, v))

    # ---- Áudio
    for idx, stream in enumerate(audio_streams, start=1):
        stream_index = int(stream.get("index", idx - 1))
        codec = str(stream.get("codec_name") or "")
        codec_fmt, codec_info, codec_id, commercial = _A_CODEC.get(
            codec, (codec.upper(), "", "", ""))
        tags = stream.get("tags") or {}
        disp = stream.get("disposition") or {}
        dur = _parse_duration_tag(stream.get("duration")) or _parse_duration_tag(_t(tags, "duration"))
        if dur is None:
            dur = duration
        st = stats.get(stream_index) or {}
        bit_rate = float(stream.get("bit_rate") or 0) or None
        if bit_rate is None and st.get("size") and dur:
            bit_rate = st["size"] * 8.0 / dur
        channels = stream.get("channels")
        layout = str(stream.get("channel_layout") or "")
        sample_rate = stream.get("sample_rate")
        sr_text = ""
        if sample_rate and str(sample_rate).isdigit():
            sr_text = f"{float(sample_rate) / 1000.0:.1f} kHz"
        depth = _bit_depth(stream)
        lossless = codec in {"truehd", "flac", "alac", "wavpack", "mlp"}
        a: list[tuple[str, str]] = [("ID", str(int(stream.get("index", idx - 1)) + 1))]
        a.append(("Formato", codec_fmt))
        a.append(("Formato/Informações", codec_info))
        a.append(("Nome Comercial", commercial))
        a.append(("ID do Codec", codec_id))
        a.append(("Duração", format_duration(dur)))
        if bit_rate:
            a.append(("Modo da taxa de bits", "Constante"))
        a.append(("Taxa de bits", format_bitrate(bit_rate)))
        if channels:
            n = int(channels)
            a.append(("Nº de canais", f"{n} canal" if n == 1 else f"{n} canais"))
        a.append(("Disposição dos canais", _CHANNEL_LAYOUT.get(layout, layout)))
        a.append(("Taxa de amostragem", sr_text))
        spf = _SPF_BY_CODEC.get(codec)
        if spf and sample_rate and str(sample_rate).isdigit():
            fps = float(sample_rate) / spf
            a.append(("Taxa de quadros", f"{fps:.3f} FPS ({spf} SPF)"))
        a.append(("Profundidade de bits", f"{depth} bits" if depth else ""))
        a.append(("Modo de compressão", "Sem perdas" if lossless else "Com perdas"))
        stream_size = st.get("size") or None
        if not stream_size and bit_rate and dur:
            stream_size = bit_rate * dur / 8.0
        if stream_size and size:
            pct = stream_size / size * 100.0
            a.append(("Tamanho do Fluxo", f"{format_size(stream_size)} ({pct:.0f}%)"))
        a.append(("Título", _t(tags, "title") or ""))
        a.append(("Biblioteca usada", _t(tags, "encoder") or ""))
        lang = _t(tags, "language")
        a.append(("Idioma", lang_display_name(lang) if lang else ""))
        service = _t(tags, "service_name", "service_type")
        if service:
            a.append(("Tipo de serviço", service))
        elif codec in {"eac3", "ac3"}:
            a.append(("Tipo de serviço", "Complete Main"))
        a.append(("Padrão", _true_false(disp.get("default"))))
        a.append(("Forçado", _true_false(disp.get("forced"))))
        a.append(("VENDOR_ID", _t(tags, "vendor_id") or ""))
        dialog = _t(tags, "dialog_norm", "dialog_normalization")
        if dialog:
            a.append(("Normalização de diálogo", dialog))
        heading = "Áudio" if len(audio_streams) == 1 else f"Áudio #{idx}"
        sections.append(_section(heading, a))

    # ---- Texto (legendas)
    for idx, stream in enumerate(text_streams, start=1):
        stream_index = int(stream.get("index", idx - 1))
        codec = str(stream.get("codec_name") or "")
        codec_fmt, codec_id, codec_info = _S_CODEC.get(
            codec, (codec.upper(), "", str(stream.get("codec_long_name") or "")))
        tags = stream.get("tags") or {}
        disp = stream.get("disposition") or {}
        st = stats.get(stream_index) or {}
        dur = st.get("end") or None
        if not dur:
            dur = _parse_duration_tag(stream.get("duration")) or _parse_duration_tag(_t(tags, "duration"))
        s: list[tuple[str, str]] = [("ID", str(int(stream.get("index", idx - 1)) + 1))]
        s.append(("Formato", codec_fmt))
        s.append(("ID do Codec", codec_id))
        s.append(("ID do Codec/Informações", codec_info))
        s.append(("Duração", format_duration(dur)))
        s.append(("Título", _t(tags, "title") or ""))
        s.append(("Biblioteca usada", _t(tags, "encoder") or ""))
        lang = _t(tags, "language")
        s.append(("Idioma", lang_display_name(lang) if lang else ""))
        s.append(("Padrão", _true_false(disp.get("default"))))
        s.append(("Forçado", _true_false(disp.get("forced"))))
        heading = "Texto" if len(text_streams) == 1 else f"Texto #{idx}"
        sections.append(_section(heading, s))

    # ---- Imagem (capa embutida)
    for stream in cover_streams:
        tags = stream.get("tags") or {}
        codec = str(stream.get("codec_name") or "")
        img_fmt = {"png": "PNG", "mjpeg": "JPEG", "jpg": "JPEG", "webp": "WebP"}.get(
            codec, codec.upper())
        long_name = _I_INFO.get(codec) or str(stream.get("codec_long_name") or "")
        i: list[tuple[str, str]] = []
        i.append(("Tipo", "Capa"))
        i.append(("Título", _t(tags, "filename", "title") or ""))
        i.append(("Formato", img_fmt))
        i.append(("Formato/Informações", long_name))
        if codec in {"png", "webp"}:
            i.append(("Compressão", "Deflate" if codec == "png" else "WebP"))
        elif codec in {"mjpeg", "jpg", "jpeg"}:
            i.append(("Compressão", "JPEG"))
        i.append(("Modo de Multiplexação", "Attachment"))
        w, h = stream.get("width"), stream.get("height")
        i.append(("Largura", f"{_spaced_int(w)} pixels" if w else ""))
        i.append(("Altura", f"{_spaced_int(h)} pixels" if h else ""))
        i.append(("Proporção da imagem",
                  _ffprobe_dar(w, h, stream.get("display_aspect_ratio"))))
        pix = str(stream.get("pix_fmt") or "")
        if pix:
            i.append(("Espaço de cores",
                      "RGB" if pix.startswith("rgb") else ("YUV" if pix.startswith("yuv") else pix)))
        depth = _bit_depth(stream)
        i.append(("Profundidade de bits", f"{depth} bits" if depth else ""))
        i.append(("Modo de compressão", "Sem perdas" if codec == "png" else "Com perdas"))
        st = stats.get(int(stream.get("index", -1))) or {}
        cover_size = st.get("size") or None
        if cover_size and size:
            i.append(("Tamanho do Fluxo",
                      f"{format_size(cover_size)} ({cover_size / size * 100:.0f}%)"))
        sections.append(_section("Imagem", i))

    return "\n\n".join(sections)


# ------------------------------------------------------------- execução
def probe_json(path: str | Path, ffprobe: str = "ffprobe", timeout: int = 120) -> dict:
    cmd = [ffprobe, "-v", "error", "-print_format", "json",
           "-show_format", "-show_streams", str(path)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout,
                              **hidden_process_kwargs())
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"Falha ao executar ffprobe: {exc}") from exc
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or "ffprobe falhou").strip()[:300])
    text = (proc.stdout or "").strip()
    if not text:
        raise RuntimeError("FFprobe não retornou dados do arquivo.")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Saída do ffprobe inválida.") from exc
    if not isinstance(data, dict) or not (data.get("format") or data.get("streams")):
        raise RuntimeError("FFprobe não retornou dados de mídia.")
    return data


def build_mediainfo(
    path: str | Path,
    ffprobe: str = "ffprobe",
    *,
    mediainfo_exe: str | None = None,
    ffmpeg: str = "ffmpeg",
) -> str:
    """Gera o texto MediaInfo de um único arquivo.

    Usa o MediaInfo CLI quando disponível (dados idênticos ao programa);
    caso contrário, usa o FFprobe com as estatísticas reais das faixas.
    """
    path = Path(path)
    exe = _find_mediainfo_cli(mediainfo_exe)
    if exe:
        try:
            return _build_mediainfo_with_cli(path, exe)
        except Exception as exc:  # noqa: BLE001 — qualquer falha cai no FFprobe
            log.warning("MediaInfo CLI falhou em %s: %s — usando FFprobe", path, exc)
    data = probe_json(path, ffprobe=ffprobe)
    stats = probe_stream_stats(path, ffprobe=ffprobe)
    first_video = next((s for s in data.get("streams", [])
                        if s.get("codec_type") == "video"
                        and not (s.get("disposition") or {}).get("attached_pic")), None)
    h264 = None
    if first_video and str(first_video.get("codec_name") or "") == "h264":
        h264 = probe_h264_params(path, ffmpeg=ffmpeg)
    return format_mediainfo_from_data(
        data, path, stats=stats, h264=h264,
        mkv_version=mkv_doctype_version(path),
    )


def discover_media(path: str | Path) -> list[Path]:
    """Arquivo único (filme) ou episódios/arquivos de vídeo de uma pasta."""
    path = Path(path)
    if path.is_file():
        return [path]
    if not path.is_dir():
        raise FileNotFoundError(f"Pasta/arquivo não encontrado: {path}")
    try:
        from core.scanner import scan_folder
        scan = scan_folder(path)
        episodes = [e.path for e in scan.sorted_episodes()]
        if episodes:
            return episodes
    except Exception:  # noqa: BLE001
        pass
    files = [p for p in path.iterdir()
             if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS]
    files.sort(key=lambda p: p.name.lower())
    if not files:
        raise FileNotFoundError(f"Nenhum arquivo de vídeo encontrado em: {path}")
    return files


def build_mediainfo_many(
    files: Sequence[Path],
    *,
    ffprobe: str = "ffprobe",
    mediainfo_exe: str | None = None,
    ffmpeg: str = "ffmpeg",
    on_progress: Callable[[int, int, Path], None] | None = None,
    cancel: threading.Event | None = None,
) -> str:
    """Gera um texto com um bloco MediaInfo por arquivo (ordem informada)."""
    blocks: list[str] = []
    total = len(files)
    for idx, path in enumerate(files, start=1):
        if cancel is not None and cancel.is_set():
            break
        if on_progress:
            on_progress(idx, total, Path(path))
        blocks.append(build_mediainfo(path, ffprobe=ffprobe,
                                      mediainfo_exe=mediainfo_exe, ffmpeg=ffmpeg))
    return "\n\n".join(blocks)
