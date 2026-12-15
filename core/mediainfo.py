"""Geração de relatório MediaInfo (estilo MediaInfo CLI) via FFprobe.

Produz o texto no formato em português (Geral / Vídeo / Áudio / Texto / Imagem),
com um bloco por arquivo — para um filme ou para todos os episódios da temporada.
"""
from __future__ import annotations

import json
import math
import subprocess
import threading
from pathlib import Path
from typing import Callable, Sequence

from utils.helpers import VIDEO_EXTENSIONS, hidden_process_kwargs
from utils.validators import lang_display_name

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


# ------------------------------------------------------------- números/texto
def _spaced_int(value: float) -> str:
    return f"{int(round(value)):,}".replace(",", " ")


def format_duration(seconds: float | None) -> str:
    """2582.6 -> '43 min 3s'; 5400 -> '1 h 30 min'."""
    if seconds is None or seconds <= 0:
        return ""
    total = int(round(float(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours} h {minutes:02d} min" if minutes else f"{hours} h"
    if minutes:
        return f"{minutes} min {secs}s" if secs else f"{minutes} min"
    return f"{secs}s"


def format_size(num_bytes: float | None) -> str:
    if num_bytes is None or num_bytes <= 0:
        return ""
    units = ["B", "KiB", "MiB", "GiB", "TiB"]
    value = float(num_bytes)
    idx = 0
    while value >= 1024 and idx < len(units) - 1:
        value /= 1024.0
        idx += 1
    if idx == 0:
        return f"{int(value)} B"
    if value >= 100:
        text = f"{value:.0f}"
    else:
        text = f"{value:.1f}".rstrip("0").rstrip(".")
    return f"{text} {units[idx]}"


def format_bitrate(bps: float | None) -> str:
    if bps is None or bps <= 0:
        return ""
    if bps >= 1000:
        return f"{_spaced_int(bps / 1000.0)} kb/s"
    return f"{int(round(bps))} b/s"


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


def _simplify_ratio(width: int | None, height: int | None, dar: str | None) -> str:
    if dar and dar not in ("0:1", "N/A"):
        return dar.replace(":", ":")
    if width and height:
        g = math.gcd(int(width), int(height))
        return f"{int(width) // g}:{int(height) // g}"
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


def _section(title: str, fields: list[tuple[str, str]]) -> str:
    lines = [title]
    for label, value in fields:
        if value is None or str(value) == "":
            continue
        lines.append(f"{label:<{LABEL_WIDTH}}: {value}")
    return "\n".join(lines)


def _true_false(flag: object) -> str:
    return "Sim" if int(flag or 0) == 1 else "Não"


# ------------------------------------------------------------- formatação
def format_mediainfo_from_data(data: dict, path: str | Path) -> str:
    """Converte o JSON do FFprobe em texto estilo MediaInfo (português)."""
    path = Path(path)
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

    fps_text = format_fps((video_streams[0].get("avg_frame_rate")
                           or video_streams[0].get("r_frame_rate"))
                          if video_streams else None)

    # ---- Geral
    uid = _mkv_segment_uid(path) if path.is_file() else None
    fmt_name = _FORMAT_NAMES.get(str(fmt.get("format_name", "")).split(",")[0].lower(),
                                 str(fmt.get("format_long_name") or fmt.get("format_name") or ""))
    g: list[tuple[str, str]] = []
    if uid is not None:
        g.append(("ID Único", f"{uid} (0x{uid:032X})"))
    g.append(("Nome completo", str(path)))
    g.append(("Formato", fmt_name))
    g.append(("Tamanho do arquivo", format_size(size)))
    g.append(("Duração", format_duration(duration)))
    g.append(("Taxa de Bits Total", format_bitrate(overall_bitrate)))
    g.append(("Taxa de quadros", fps_text))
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
    for key, value in ftags.items():
        if str(key).lower() in known or value in (None, ""):
            continue
        g.append((str(key), str(value)))
    sections = [_section("Geral", g)]

    # ---- Vídeo
    for idx, stream in enumerate(video_streams, start=1):
        codec = str(stream.get("codec_name") or "")
        codec_fmt, codec_id = _V_CODEC.get(codec, (codec.upper(), ""))
        tags = stream.get("tags") or {}
        disp = stream.get("disposition") or {}
        width, height = stream.get("width"), stream.get("height")
        dur = _parse_duration_tag(stream.get("duration")) or _parse_duration_tag(_t(tags, "duration"))
        if dur is None:
            dur = duration
        bit_rate = float(stream.get("bit_rate") or 0) or None
        if bit_rate is None:
            bps = _t(tags, "bps", "bps-eng")
            if bps and str(bps).isdigit():
                bit_rate = float(bps)
        fps_val, _ = _parse_fraction(stream.get("avg_frame_rate") or stream.get("r_frame_rate"))
        r_fps, _ = _parse_fraction(stream.get("r_frame_rate"))
        avg_fps, _ = _parse_fraction(stream.get("avg_frame_rate"))
        fps_mode = ""
        if r_fps and avg_fps:
            fps_mode = "Constante" if abs(r_fps - avg_fps) < 0.01 else "Variável"

        v: list[tuple[str, str]] = [("ID", str(int(stream.get("index", idx - 1)) + 1))]
        v.append(("Formato", codec_fmt))
        v.append(("Formato/Informações", str(stream.get("codec_long_name") or "")))
        v.append(("Perfil do Formato", _level_text(stream.get("profile"), stream.get("level"))))
        refs = stream.get("refs")
        if refs:
            v.append(("Conf. do Formato", f"{refs} Ref Frames"))
        v.append(("ID do Codec", codec_id))
        v.append(("Duração", format_duration(dur)))
        v.append(("Taxa de bits", format_bitrate(bit_rate)))
        v.append(("Largura", f"{_spaced_int(width)} pixels" if width else ""))
        v.append(("Altura", f"{_spaced_int(height)} pixels" if height else ""))
        v.append(("Proporção da imagem",
                  _simplify_ratio(width, height, stream.get("display_aspect_ratio"))))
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
        scan = {"progressive": "Progressivo", "tt": "Entrelaçado (Top Field First)",
                "bb": "Entrelaçado (Bottom Field First)"}.get(field_order, field_order)
        v.append(("Tipo de Scan", scan))
        if bit_rate and width and height and fps_val:
            v.append(("Bits/(Pixels*Quadros)",
                      f"{bit_rate / (width * height * fps_val):.3f}"))
        if bit_rate and dur and size:
            stream_size = bit_rate * dur / 8.0
            pct = (stream_size / size * 100.0) if size else 0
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
        codec = str(stream.get("codec_name") or "")
        codec_fmt, codec_info, codec_id, commercial = _A_CODEC.get(
            codec, (codec.upper(), "", "", ""))
        tags = stream.get("tags") or {}
        disp = stream.get("disposition") or {}
        dur = _parse_duration_tag(stream.get("duration")) or _parse_duration_tag(_t(tags, "duration"))
        if dur is None:
            dur = duration
        bit_rate = float(stream.get("bit_rate") or 0) or None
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
        a.append(("Profundidade de bits", f"{depth} bits" if depth else ""))
        a.append(("Modo de compressão", "Sem perdas" if lossless else "Com perdas"))
        if bit_rate and dur and size:
            stream_size = bit_rate * dur / 8.0
            pct = (stream_size / size * 100.0) if size else 0
            a.append(("Tamanho do Fluxo", f"{format_size(stream_size)} ({pct:.0f}%)"))
        a.append(("Título", _t(tags, "title") or ""))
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
        codec = str(stream.get("codec_name") or "")
        codec_fmt, codec_id, codec_info = _S_CODEC.get(
            codec, (codec.upper(), "", str(stream.get("codec_long_name") or "")))
        tags = stream.get("tags") or {}
        disp = stream.get("disposition") or {}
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
        long_name = str(stream.get("codec_long_name") or "")
        i: list[tuple[str, str]] = []
        i.append(("Tipo", "Capa"))
        i.append(("Título", _t(tags, "filename", "title") or ""))
        i.append(("Formato", img_fmt))
        i.append(("Formato/Informações", long_name))
        i.append(("Modo de Multiplexação", "Attachment"))
        w, h = stream.get("width"), stream.get("height")
        i.append(("Largura", f"{_spaced_int(w)} pixels" if w else ""))
        i.append(("Altura", f"{_spaced_int(h)} pixels" if h else ""))
        i.append(("Proporção da imagem",
                  _simplify_ratio(w, h, stream.get("display_aspect_ratio"))))
        pix = str(stream.get("pix_fmt") or "")
        if pix:
            i.append(("Espaço de cores",
                      "RGB" if pix.startswith("rgb") else ("YUV" if pix.startswith("yuv") else pix)))
        depth = _bit_depth(stream)
        i.append(("Profundidade de bits", f"{depth} bits" if depth else ""))
        sections.append(_section("Imagem", i))

    return "\n\n".join(sections)


# ------------------------------------------------------------- FFprobe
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


def build_mediainfo(path: str | Path, ffprobe: str = "ffprobe") -> str:
    """Gera o texto MediaInfo de um único arquivo."""
    path = Path(path)
    data = probe_json(path, ffprobe=ffprobe)
    return format_mediainfo_from_data(data, path)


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
        blocks.append(build_mediainfo(path, ffprobe=ffprobe))
    return "\n\n".join(blocks)
