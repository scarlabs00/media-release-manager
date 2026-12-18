"""Análise de mídia via FFprobe e verificação de DUAL (2 idiomas de áudio).

Importante: o idioma é sempre o *declarado* (tag de idioma da faixa). A ausência
de tag é reportada como "não confirmado" — nunca afirmamos que uma faixa está em
determinado idioma apenas por falta/presença de tag.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from utils.helpers import app_data_dir, hidden_process_kwargs
from utils.logger import get_logger
from utils.validators import is_english, is_portuguese, lang_display_name, normalize_lang

log = get_logger("media_probe")

_RE_DUAL = re.compile(r"(?<![A-Za-z])dual(?![A-Za-z])", re.IGNORECASE)


def mentions_dual(*texts: str | None) -> bool:
    """Detecta marcação DUAL em tags de release ou nomes de arquivo/pasta."""
    return any(bool(t) and bool(_RE_DUAL.search(t)) for t in texts)


@dataclass
class VideoTrack:
    index: int
    codec: str
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    profile: str | None = None
    bitrate: int | None = None
    hdr: bool = False
    pix_fmt: str | None = None

    @property
    def resolution(self) -> str:
        return f"{self.width}x{self.height}" if self.width and self.height else "—"


@dataclass
class AudioTrack:
    index: int
    codec: str
    language: str | None = None
    title: str = ""
    channels: int | None = None
    sample_rate: int | None = None
    bitrate: int | None = None
    default: bool = False

    @property
    def language_code(self) -> str | None:
        return normalize_lang(self.language)

    @property
    def language_name(self) -> str:
        return lang_display_name(self.language) if self.language else "Sem tag"


@dataclass
class SubtitleTrack:
    index: int
    codec: str
    language: str | None = None
    title: str = ""

    @property
    def language_code(self) -> str | None:
        return normalize_lang(self.language)

    @property
    def language_name(self) -> str:
        return lang_display_name(self.language) if self.language else "Sem tag"


@dataclass
class MediaInfo:
    path: Path
    container: str = ""
    duration: float | None = None
    size: int = 0
    bitrate: int | None = None
    video: list[VideoTrack] = field(default_factory=list)
    audio: list[AudioTrack] = field(default_factory=list)
    subtitle_codecs: list[str] = field(default_factory=list)
    subtitles: list[SubtitleTrack] = field(default_factory=list)
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error

    @property
    def audio_count(self) -> int:
        return len(self.audio)

    @property
    def declared_languages(self) -> list[str]:
        """Códigos de idioma declarados (sem duplicatas, ignorando 'und')."""
        seen: list[str] = []
        for track in self.audio:
            code = track.language_code
            if code and code != "und" and code not in seen:
                seen.append(code)
        return seen

    @property
    def has_portuguese(self) -> bool:
        return any(is_portuguese(t.language) for t in self.audio)

    @property
    def has_english(self) -> bool:
        return any(is_english(t.language) for t in self.audio)

    @property
    def video_summary(self) -> str:
        if not self.video:
            return "—"
        v = self.video[0]
        parts = [v.codec, v.resolution]
        if v.fps:
            parts.append(f"{v.fps:.3f}fps".replace(".000fps", "fps"))
        if v.hdr:
            parts.append("HDR")
        return " ".join(parts)

    @property
    def audio_codecs_summary(self) -> str:
        """Codecs de áudio por faixa (com canais), ex.: 'eac3 6ch | aac 2ch'."""
        if not self.audio:
            return "—"
        parts = []
        for t in self.audio:
            ch = f"{t.channels}ch" if t.channels else ""
            parts.append(" ".join(x for x in (t.codec, ch) if x))
        return " | ".join(parts)

    @property
    def audio_summary(self) -> str:
        if not self.audio:
            return "sem áudio"
        parts = []
        for t in self.audio:
            label = t.language_name
            ch = f"{t.channels}ch" if t.channels else ""
            parts.append(" ".join(x for x in (label, t.codec, ch) if x))
        return " | ".join(parts)

    @property
    def subtitle_summary(self) -> str:
        """Resumo das faixas de legenda: idioma (codec), por exemplo 'Português (subrip)'."""
        if not self.subtitles:
            return "—"
        parts = []
        for t in self.subtitles:
            if t.language:
                parts.append(f"{t.language_name} ({t.codec})")
            else:
                parts.append(t.codec)
        return " | ".join(parts)


def _bundled_tool(tool: str) -> str | None:
    """Procura FFmpeg/FFprobe locais: app_data/ffmpeg/bin e, no app instalado,
    a pasta ffmpeg/bin ao lado do executável (embutida pelo instalador)."""
    stem = Path(tool).stem.lower()
    if stem not in ("ffmpeg", "ffprobe"):
        return None
    names = [stem]
    if os.name == "nt":
        names.insert(0, f"{stem}.exe")
    candidate_dirs = [app_data_dir() / "ffmpeg" / "bin"]
    if getattr(sys, "frozen", False):
        candidate_dirs.append(Path(sys.executable).resolve().parent / "ffmpeg" / "bin")
    for bin_dir in candidate_dirs:
        for name in names:
            candidate = bin_dir / name
            if candidate.is_file():
                return str(candidate)
    return None


def tool_path(tool: str) -> str | None:
    """Devolve o caminho do executável (caminho completo, PATH ou instalação local)."""
    if not tool:
        return None
    if os.path.isfile(tool):
        return tool
    found = shutil.which(tool)
    if found:
        return found
    return _bundled_tool(tool)


def missing_tool_message(tool: str, friendly: str = "FFmpeg/FFprobe") -> str:
    """Mensagem única e acionável quando um executável não é encontrado."""
    return (
        f"{friendly} não encontrado (procurei por '{tool}').\n\n"
        "Como resolver no Windows:\n"
        "  1) Rode instalar.bat na pasta do app (baixa e configura tudo automaticamente), ou\n"
        "  2) Instale pelo PowerShell:  winget install -e --id Gyan.FFmpeg\n"
        "     (depois FECHE e ABRA o app novamente para pegar o PATH)\n"
        "  3) Ou baixe em https://www.gyan.dev/ffmpeg/builds/ (ffmpeg-release-essentials.zip),\n"
        "     descompacte e aponte os caminhos em Configurações → Executável FFmpeg/FFprobe.\n"
        f"Se o FFmpeg já está instalado, use Configurações para informar o caminho de {friendly}."
    )


def ensure_tool(tool: str, friendly: str = "FFmpeg/FFprobe") -> str:
    """Verifica a existência do executável ou lança RuntimeError com instruções."""
    resolved = tool_path(tool)
    if not resolved:
        raise RuntimeError(missing_tool_message(tool, friendly))
    return resolved


# ------------------------------------------------------------------ parsing
def _parse_fps(value: str | None) -> float | None:
    if not value:
        return None
    if "/" in value:
        num, _, den = value.partition("/")
        try:
            den_f = float(den)
            return round(float(num) / den_f, 3) if den_f else None
        except ValueError:
            return None
    try:
        return round(float(value), 3)
    except ValueError:
        return None


def _is_hdr(stream: dict) -> bool:
    if stream.get("color_transfer") in {"smpte2084", "arib-std-b67"}:
        return True
    side_data = stream.get("side_data_list") or []
    return any("DOVI" in str(item.get("side_data_type", "")).upper() or
               "HDR" in str(item.get("side_data_type", "")).upper() for item in side_data)


def parse_probe_json(data: dict, path: Path) -> MediaInfo:
    """Converte o JSON do ffprobe em MediaInfo (função pura, testável)."""
    fmt = data.get("format", {}) or {}
    info = MediaInfo(path=path)
    info.container = fmt.get("format_name", "")
    try:
        info.duration = float(fmt["duration"]) if fmt.get("duration") else None
    except (TypeError, ValueError):
        info.duration = None
    try:
        info.size = int(fmt.get("size") or 0)
        info.bitrate = int(fmt["bit_rate"]) if fmt.get("bit_rate") else None
    except (TypeError, ValueError):
        info.size, info.bitrate = 0, None

    for stream in data.get("streams", []) or []:
        kind = stream.get("codec_type")
        try:
            index = int(stream.get("index", 0))
        except (TypeError, ValueError):
            index = 0
        if kind == "video":
            disposition = stream.get("disposition") or {}
            if disposition.get("attached_pic"):
                continue  # capa embutida não é o vídeo principal
            info.video.append(VideoTrack(
                index=index,
                codec=str(stream.get("codec_name", "?")),
                width=stream.get("width"),
                height=stream.get("height"),
                fps=_parse_fps(stream.get("avg_frame_rate") or stream.get("r_frame_rate")),
                profile=stream.get("profile"),
                bitrate=int(stream["bit_rate"]) if str(stream.get("bit_rate", "")).isdigit() else None,
                hdr=_is_hdr(stream),
                pix_fmt=stream.get("pix_fmt"),
            ))
        elif kind == "audio":
            tags = stream.get("tags") or {}
            language = tags.get("language") or tags.get("LANGUAGE")
            try:
                channels = int(stream["channels"]) if stream.get("channels") else None
            except (TypeError, ValueError):
                channels = None
            try:
                sample_rate = int(stream["sample_rate"]) if stream.get("sample_rate") else None
            except (TypeError, ValueError):
                sample_rate = None
            info.audio.append(AudioTrack(
                index=index,
                codec=str(stream.get("codec_name", "?")),
                language=str(language) if language else None,
                title=str(tags.get("title") or tags.get("TITLE") or ""),
                channels=channels,
                sample_rate=sample_rate,
                bitrate=int(stream["bit_rate"]) if str(stream.get("bit_rate", "")).isdigit() else None,
                default=bool((stream.get("disposition") or {}).get("default")),
            ))
        elif kind == "subtitle":
            tags = stream.get("tags") or {}
            language = tags.get("language") or tags.get("LANGUAGE")
            codec = str(stream.get("codec_name", "?"))
            info.subtitle_codecs.append(codec)
            info.subtitles.append(SubtitleTrack(
                index=index,
                codec=codec,
                language=str(language) if language else None,
                title=str(tags.get("title") or tags.get("TITLE") or ""),
            ))
    return info


def probe_file(path: str | Path, ffprobe: str = "ffprobe", timeout: int = 120) -> MediaInfo:
    """Analisa um arquivo com FFprobe. Erros são devolvidos em MediaInfo.error."""
    path = Path(path)
    if not tool_path(ffprobe):
        return MediaInfo(path=path, error=missing_tool_message(ffprobe, "FFprobe"))
    cmd = [ffprobe, "-v", "error", "-print_format", "json", "-show_format",
           "-show_streams", str(path)]
    try:
        # FFprobe sempre emite UTF-8 (tags como "Português (Brasil)"); sem isso o
        # Windows decodifica como cp1252, quebra no meio do JSON e devolve mídia vazia.
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout,
                              **hidden_process_kwargs())
    except (OSError, subprocess.SubprocessError) as exc:
        return MediaInfo(path=path, error=f"Falha ao executar ffprobe: {exc}")
    if proc.returncode != 0:
        return MediaInfo(path=path, error=(proc.stderr or "ffprobe falhou").strip()[:200])
    stdout = (proc.stdout or "").strip()
    if not stdout:
        return MediaInfo(path=path, error="FFprobe não retornou dados do arquivo.")
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        return MediaInfo(path=path, error="Saída do ffprobe inválida.")
    if not isinstance(data, dict) or not (data.get("format") or data.get("streams")):
        return MediaInfo(path=path, error="FFprobe não retornou dados de mídia.")
    return parse_probe_json(data, path)


def probe_folder(files: Sequence[Path], *, ffprobe: str = "ffprobe",
                 on_progress: Callable[[int, int, MediaInfo], None] | None = None,
                 cancel: threading.Event | None = None) -> list[MediaInfo]:
    ensure_tool(ffprobe, "FFprobe")
    results: list[MediaInfo] = []
    total = len(files)
    for idx, path in enumerate(files, start=1):
        if cancel is not None and cancel.is_set():
            results.append(MediaInfo(path=Path(path), error="Cancelado."))
            continue
        info = probe_file(path, ffprobe=ffprobe)
        results.append(info)
        if on_progress:
            on_progress(idx, total, info)
    return results


# ------------------------------------------------------ verificação DUAL
@dataclass
class DualCheckResult:
    path: Path
    audio_count: int
    declared_languages: list[str]
    has_portuguese: bool
    has_english: bool
    status: str  # ok | warn | error | unconfirmed
    message: str


def check_dual_audio(info: MediaInfo, required_languages: int = 2) -> DualCheckResult:
    """Verifica se o episódio tem `required_languages` idiomas de áudio (DUAL).

    Critérios (baseados em idioma declarado nas tags):
    - ok: >= 2 idiomas distintos declarados
    - warn: faixas suficientes, mas apenas 1 idioma declarado (ex.: 2x eng)
    - unconfirmed: faixas suficientes, mas há faixas sem tag de idioma
    - error: menos faixas de áudio que o exigido (ou arquivo ilegível)
    """
    if info.error:
        return DualCheckResult(info.path, 0, [], False, False, "error",
                               f"Não foi possível analisar: {info.error}")
    langs = info.declared_languages
    count = info.audio_count
    base = (info.path, count, langs, info.has_portuguese, info.has_english)

    if count < required_languages:
        return DualCheckResult(*base, "error",
                               f"{count} faixa(s) de áudio; DUAL exige {required_languages} idiomas")
    if len(langs) >= required_languages:
        names = ", ".join(lang_display_name(c) for c in langs[:required_languages])
        return DualCheckResult(*base, "ok", f"{len(langs)} idiomas declarados ({names})")

    untagged = [t for t in info.audio if not t.language or t.language_code in (None, "und")]
    if untagged and len(langs) < required_languages:
        return DualCheckResult(
            *base, "unconfirmed",
            f"{count} faixa(s), mas {len(untagged)} sem tag de idioma "
            f"(declarado: {', '.join(langs) or 'nenhum'})")
    return DualCheckResult(
        *base, "warn",
        f"{count} faixa(s) com apenas 1 idioma declarado ({', '.join(langs) or 'nenhum'})")


def check_dual_folder(
    files: Sequence[Path],
    *,
    ffprobe: str = "ffprobe",
    required_languages: int = 2,
    on_progress: Callable[[int, int, DualCheckResult], None] | None = None,
    cancel: threading.Event | None = None,
) -> list[DualCheckResult]:
    """Analisa vários episódios e aplica a checagem DUAL (2 idiomas de áudio).

    Lança RuntimeError se o FFprobe não estiver disponível (uma única vez).
    """
    ensure_tool(ffprobe, "FFprobe")
    results: list[DualCheckResult] = []
    total = len(files)
    for idx, path in enumerate(files, start=1):
        if cancel is not None and cancel.is_set():
            results.append(DualCheckResult(Path(path), 0, [], False, False, "error",
                                           "Cancelado."))
        else:
            info = probe_file(path, ffprobe=ffprobe)
            results.append(check_dual_audio(info, required_languages))
        if on_progress:
            on_progress(idx, total, results[-1])
    return results


def summarize_dual(results: Sequence[DualCheckResult]) -> dict:
    """Resumo agregado para a interface/dashboard."""
    counts = {"ok": 0, "warn": 0, "unconfirmed": 0, "error": 0}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
    failing = [r for r in results if r.status != "ok"]
    return {
        "total": len(results),
        "counts": counts,
        "all_ok": bool(results) and not failing,
        "failing": failing,
    }
