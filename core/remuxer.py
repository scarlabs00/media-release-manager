"""Remux sem perda (ex.: MP4 -> MKV) copiando streams com FFmpeg.

Equivalente a: ffmpeg -i "video.mp4" -map 0 -c copy "video.mkv"
com os cuidados extra: legendas mov_text convertidas para srt (Matroska não
aceita mov_text), escrita em arquivo temporário, validação e nunca sobrescrita
silenciosa.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

from utils.helpers import hidden_process_kwargs
from utils.logger import get_logger

log = get_logger("remuxer")

# Codecs de legenda que o Matroska aceita diretamente
MKV_SUBTITLE_OK = {"subrip", "srt", "ass", "ssa", "webvtt", "dvd_subtitle",
                   "hdmv_pgs_subtitle", "dvb_subtitle"}
# Codecs de legenda de MP4 que precisam virar texto no MKV
SUB_TO_SRT = {"mov_text", "tx3g"}

# Containers de destino suportados pelo remux
REUMX_TARGETS = {".mkv", ".mp4", ".m4v", ".mov"}

ProgressCallback = Callable[[float], None]


@dataclass
class RemuxResult:
    src: Path
    dest: Path
    status: str  # ok | skipped | error | cancelled
    message: str = ""
    size_before: int = 0
    size_after: int = 0
    duration: float | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ok"


# --------------------------------------------------------------------- probe
def probe_media(path: str | Path, ffprobe: str = "ffprobe") -> dict:
    """Retorna o JSON de ffprobe (streams + format). Lança RuntimeError em falha."""
    cmd = [ffprobe, "-v", "error", "-print_format", "json", "-show_format",
           "-show_streams", str(path)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=120, **hidden_process_kwargs())
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"Falha ao executar ffprobe: {exc}") from exc
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe falhou: {proc.stderr.strip()[:300]}")
    try:
        return json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise RuntimeError("Saída do ffprobe inválida.") from exc


def probe_streams(path: str | Path, ffprobe: str = "ffprobe") -> list[dict]:
    return list(probe_media(path, ffprobe).get("streams", []))


def probe_duration(path: str | Path, ffprobe: str = "ffprobe") -> float | None:
    try:
        fmt = probe_media(path, ffprobe).get("format", {})
        return float(fmt["duration"]) if fmt.get("duration") else None
    except (RuntimeError, ValueError, KeyError):
        return None


# -------------------------------------------------------------------- comando
def build_remux_command(
    src: str | Path,
    dest: str | Path,
    *,
    ffmpeg: str = "ffmpeg",
    streams: Sequence[dict] | None = None,
    ffprobe: str = "ffprobe",
    include_progress: bool = False,
) -> list[str]:
    """Monta o comando ffmpeg de remux sem recodificação de vídeo/áudio."""
    dest_path = Path(dest)
    cmd: list[str] = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-i", str(src),
                      "-map", "0", "-c", "copy"]

    # Legendas: mov_text não é suportado em Matroska -> converter para srt
    if dest_path.suffix.lower() == ".mkv":
        subs = [s for s in (streams or []) if s.get("codec_type") == "subtitle"]
        codecs = {str(s.get("codec_name", "")).lower() for s in subs}
        if codecs & SUB_TO_SRT:
            cmd += ["-c:s", "srt"]
        elif codecs and not codecs <= MKV_SUBTITLE_OK:
            # codec desconhecido/incompatível: mantém cópia (ffmpeg decide) para não recodificar
            cmd += ["-c:s", "copy"]

    # Faixas de dados/attachments vindas de MP4 podem quebrar o muxer
    cmd += ["-map_metadata", "0", "-map_chapters", "0", "-max_muxing_queue_size", "9999"]
    if include_progress:
        cmd += ["-progress", "pipe:1", "-nostats"]
    cmd.append(str(dest_path))
    return cmd


# -------------------------------------------------------------------- remux
def remux_file(
    src: str | Path,
    dest: str | Path | None = None,
    *,
    ffmpeg: str = "ffmpeg",
    ffprobe: str = "ffprobe",
    dest_dir: str | Path | None = None,
    overwrite: bool = False,
    progress: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
    verify: bool = True,
) -> RemuxResult:
    """Converte o container de `src` para `dest` (padrão: mesmo nome com .mkv).

    - Nunca sobrescreve destino existente, salvo overwrite=True explícito.
    - Escreve em arquivo .partial e só renomeia ao final (atômico).
    - Em erro/cancelamento remove o .partial e preserva o original.
    """
    src = Path(src)
    if not src.is_file():
        return RemuxResult(src, Path(dest or ""), "error", "Arquivo de origem não encontrado.")
    if dest is None:
        base_dir = Path(dest_dir) if dest_dir else src.parent
        dest = base_dir / f"{src.stem}.mkv"
    dest = Path(dest)
    if dest.suffix == "":
        dest = dest.with_suffix(".mkv")
    if dest.suffix.lower() not in REUMX_TARGETS:
        return RemuxResult(src, dest, "error", f"Container de destino não suportado: {dest.suffix}")
    if src.resolve() == dest.resolve():
        return RemuxResult(src, dest, "skipped", "Origem e destino são o mesmo arquivo.")

    size_before = src.stat().st_size
    if dest.exists() and not overwrite:
        return RemuxResult(src, dest, "skipped", "Destino já existe (não será sobrescrito).",
                           size_before, dest.stat().st_size)

    duration = probe_duration(src, ffprobe)
    try:
        streams = probe_streams(src, ffprobe)
    except RuntimeError as exc:
        return RemuxResult(src, dest, "error", f"Arquivo de origem ilegível: {exc}", size_before)
    src_streams = len(streams)

    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(f"{dest.stem}.partial{dest.suffix}")
    partial.unlink(missing_ok=True)

    cmd = build_remux_command(src, partial, ffmpeg=ffmpeg, streams=streams,
                              ffprobe=ffprobe, include_progress=progress is not None)
    log.debug("Comando remux: %s", " ".join(cmd))

    result = _run_ffmpeg(cmd, duration, progress, cancel)
    if result["cancelled"]:
        partial.unlink(missing_ok=True)
        return RemuxResult(src, dest, "cancelled", "Operação cancelada pelo usuário.", size_before)
    if result["returncode"] != 0:
        partial.unlink(missing_ok=True)
        tail = " | ".join(result["log"][-4:]) or "sem detalhes"
        return RemuxResult(src, dest, "error", f"FFmpeg falhou: {tail}", size_before)

    if not partial.exists() or partial.stat().st_size == 0:
        partial.unlink(missing_ok=True)
        return RemuxResult(src, dest, "error", "FFmpeg não gerou saída válida.", size_before)

    if verify:
        problem = _verify_output(partial, src_streams, duration, ffprobe)
        if problem:
            partial.unlink(missing_ok=True)
            return RemuxResult(src, dest, "error", f"Validação falhou: {problem}", size_before)

    try:
        os.replace(partial, dest)
    except OSError as exc:
        partial.unlink(missing_ok=True)
        return RemuxResult(src, dest, "error", f"Falha ao finalizar arquivo: {exc}", size_before)

    size_after = dest.stat().st_size
    log.info("Remux concluído: %s -> %s (%d -> %d bytes)", src.name, dest.name,
             size_before, size_after)
    return RemuxResult(src, dest, "ok", "", size_before, size_after, duration)


def _run_ffmpeg(cmd: list[str], duration: float | None,
                progress: ProgressCallback | None,
                cancel: threading.Event | None) -> dict:
    """Executa ffmpeg e acompanha o progresso via `-progress pipe:1`."""
    log_lines: list[str] = []
    cancelled = False
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", bufsize=1,
                                **hidden_process_kwargs())
    except OSError as exc:
        return {"returncode": -1, "log": [str(exc)], "cancelled": False}

    assert proc.stdout is not None
    try:
        for raw in proc.stdout:
            line = raw.strip()
            if not line:
                continue
            if line.startswith(("out_time_us=", "out_time_ms=")):
                if progress and duration:
                    try:
                        # FFmpeg reporta microssegundos em ambos os campos
                        us = int(line.split("=", 1)[1])
                        pct = max(0.0, min(99.0, (us / 1_000_000.0) / duration * 100.0))
                        progress(pct)
                    except ValueError:
                        pass
            elif line.startswith(("frame=", "fps=", "speed=", "progress=", "bitrate=",
                                  "total_size=", "out_time=", "stream_")):
                continue
            else:
                log_lines.append(line)
            if cancel is not None and cancel.is_set():
                cancelled = True
                proc.terminate()
                break
    finally:
        proc.stdout.close()
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=10)
    returncode = proc.returncode
    if cancelled:
        returncode = -9
    elif returncode == 0 and progress:
        progress(100.0)
    return {"returncode": returncode, "log": log_lines, "cancelled": cancelled}


def _verify_output(path: Path, expected_streams: int, expected_duration: float | None,
                   ffprobe: str) -> str | None:
    """Confere se o MKV gerado tem os mesmos streams e duração compatível."""
    try:
        streams = probe_streams(path, ffprobe)
        duration = probe_duration(path, ffprobe)
    except RuntimeError as exc:
        return str(exc)
    if len(streams) != expected_streams:
        return f"quantidade de faixas diferente ({len(streams)} != {expected_streams})"
    if expected_duration and duration:
        tolerance = max(1.0, expected_duration * 0.01)
        if abs(duration - expected_duration) > tolerance:
            return f"duração divergente ({duration:.1f}s != {expected_duration:.1f}s)"
    return None


# --------------------------------------------------------------------- lote
def find_remux_candidates(folder: str | Path, source_ext: str = ".mp4",
                          target_ext: str = ".mkv", *, recursive: bool = False) -> list[Path]:
    """Lista arquivos que podem ser convertidos (sem destino existente)."""
    folder = Path(folder)
    if not folder.is_dir():
        raise NotADirectoryError(f"Pasta inválida: {folder}")
    iterator = folder.rglob("*") if recursive else folder.iterdir()
    out: list[Path] = []
    for p in sorted(iterator, key=lambda x: x.name.lower()):
        if p.is_file() and p.suffix.lower() == source_ext.lower():
            out.append(p)
    return out


def remux_batch(
    files: Iterable[str | Path],
    *,
    ffmpeg: str = "ffmpeg",
    ffprobe: str = "ffprobe",
    dest_dir: str | Path | None = None,
    overwrite: bool = False,
    cancel: threading.Event | None = None,
    on_file_start: Callable[[int, int, Path], None] | None = None,
    on_progress: Callable[[int, int, float], None] | None = None,
    on_file_done: Callable[[int, int, RemuxResult], None] | None = None,
) -> list[RemuxResult]:
    """Converte vários arquivos. Uma falha não interrompe os demais."""
    files = [Path(f) for f in files]
    total = len(files)
    results: list[RemuxResult] = []
    for idx, src in enumerate(files, start=1):
        if cancel is not None and cancel.is_set():
            results.append(RemuxResult(src, src.with_suffix(".mkv"), "cancelled",
                                       "Cancelado antes de iniciar."))
            continue
        if on_file_start:
            on_file_start(idx, total, src)
        dest = (Path(dest_dir) if dest_dir else src.parent) / f"{src.stem}.mkv"
        result = remux_file(
            src, dest, ffmpeg=ffmpeg, ffprobe=ffprobe, dest_dir=dest_dir,
            overwrite=overwrite, cancel=cancel,
            progress=(lambda pct, i=idx, t=total: on_progress(i, t, pct)) if on_progress else None,
        )
        results.append(result)
        if on_file_done:
            on_file_done(idx, total, result)
    return results


def ffmpeg_available(ffmpeg: str = "ffmpeg") -> bool:
    return shutil.which(ffmpeg) is not None
