"""Geração de screenshots com FFmpeg, sempre fora da pasta da mídia.

Regras:
- Séries: 6 imagens por temporada, sorteadas entre episódios diferentes
  (se houver menos episódios que imagens, distribui entre eles).
- Filmes: 6 imagens ao longo do filme.
- Posições estratificadas dentro de cada vídeo (evita capturas próximas).
- Em volta do horário escolhido, analisa uma janela curta de frames (nitidez,
  brilho e corte de cena) e captura o frame mais nítido fora de transições;
  novas tentativas quando o frame é considerado tela preta.
- A pasta de saída é validada: nunca pode ser a pasta da mídia nem estar
  dentro dela; nada é criado na pasta da série/filme.
"""
from __future__ import annotations

import os
import random
import re
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

from core.remuxer import probe_duration
from utils.helpers import app_data_dir, hidden_process_kwargs, sanitize_filename
from utils.logger import get_logger

log = get_logger("screenshots")

SHOT_START = 0.10   # 10% inicial do vídeo
SHOT_END = 0.90     # 90% (evita abertura/créditos finais)
ANALYSIS_WINDOW = 0.75  # segundos para cada lado do horário sorteado
ANALYSIS_MAX_WIDTH = 640  # largura usada só na análise (extração mantém a real)
SCENE_CUT_THRESHOLD = 0.30  # score de cena acima disso = corte/transição
INTERLACE_SAMPLE_SECONDS = 5.0
_RE_YAVG = re.compile(r"signalstats\.YAVG=([\d.]+)")
_RE_FRAME = re.compile(
    r"^\s*frame:\s*\d+\s+pts:\s*-?\d+\s+pts_time:\s*(-?[\d.]+)")
_RE_METRIC = re.compile(
    r"^lavfi\.(blur|scene_score|signalstats\.YAVG)=(-?[\d.]+)")
_RE_IDET_MULTI = re.compile(
    r"Multi frame detection:\s*TFF:\s*(\d+)\s+BFF:\s*(\d+)\s+"
    r"Progressive:\s*(\d+)\s+Undetermined:\s*(\d+)")

ProgressFn = Callable[[int, int, str], None]


@dataclass
class ScreenshotResult:
    path: Path
    source: Path | None
    timestamp: float
    status: str  # ok | error | cancelled
    message: str = ""
    brightness: float | None = None


@dataclass
class FrameSample:
    """Métricas de um frame candidato (tempo absoluto em segundos)."""
    time: float
    blur: float | None = None
    brightness: float | None = None
    scene: float = 0.0


# ------------------------------------------------------------ caminhos
def resolve_screenshots_root(value: str | Path | None,
                             base_dir: str | Path | None = None) -> Path:
    """Resolve a pasta raiz de screenshots.

    Com `base_dir` (normalmente a pasta um nível acima da mídia), caminhos
    relativos — inclusive o padrão "screenshots" — ficam ao lado da temporada/
    filme, fora da pasta da mídia. Sem `base_dir`, relativo = app data.
    Não cria diretórios: a validação de destino acontece antes de qualquer escrita.
    """
    raw = str(value).strip() if value else ""
    anchor = Path(base_dir).expanduser() if base_dir else app_data_dir()
    if not raw:
        root = anchor / "screenshots"
    else:
        root = Path(raw).expanduser()
        if not root.is_absolute():
            root = anchor / root
    return root.resolve()


def ensure_outside_media(root: Path, media_dir: Path) -> None:
    """Bloqueia qualquer destino igual ou dentro da pasta da mídia."""
    root_r = Path(root).resolve()
    media_r = Path(media_dir).resolve()
    if root_r == media_r or media_r in root_r.parents or root_r in media_r.parents:
        raise ValueError(
            "A pasta de screenshots não pode ser a pasta da mídia nem estar dentro dela "
            f"(mídia: {media_r}). Escolha outra pasta nas Configurações."
        )


def output_dir_for(root: Path, *, series: str | None = None, season: int | None = None,
                   movie: str | None = None) -> Path:
    """Estrutura: <root>/<Serie>/S01/  ou  <root>/<Filme>/"""
    if movie:
        name = sanitize_filename(movie) or "Filme"
        return Path(root) / name
    base = sanitize_filename(series or "Serie") or "Serie"
    if season is not None:
        return Path(root) / base / f"S{int(season):02d}"
    return Path(root) / base


def name_prefix_for(*, series: str | None = None, season: int | None = None,
                    movie: str | None = None) -> str:
    """Serie.S01 (série) ou Nome.Do.Filme (filme) — vira Serie.S01-01.jpg."""
    if movie:
        base = sanitize_filename(movie.replace(" ", ".")) or "Filme"
        return base
    base = sanitize_filename((series or "Serie").replace(" ", ".")) or "Serie"
    if season is not None:
        return f"{base}.S{int(season):02d}"
    return base


# ------------------------------------------------------------- seleção
def allocate_shots(files: Sequence[Path], count: int, rng: random.Random) -> list[tuple[Path, int]]:
    """Sorteia episódios e distribui `count` imagens entre eles."""
    files = list(files)
    if not files:
        return []
    if len(files) >= count:
        chosen = rng.sample(files, count)
        return [(f, 1) for f in chosen]
    shuffled = files[:]
    rng.shuffle(shuffled)
    base, extra = divmod(count, len(shuffled))
    return [(f, base + (1 if i < extra else 0)) for i, f in enumerate(shuffled)]


def plan_shot_episodes(files: Sequence[Path], count: int, rng: random.Random) -> list[Path]:
    """Lista um episódio por imagem (permite ao usuário trocar cada escolha na UI)."""
    if count <= 0:
        return []
    picks: list[Path] = []
    for path, n in allocate_shots(files, count, rng):
        picks.extend([path] * n)
    return picks


def format_time_text(seconds: float) -> str:
    """Segundos -> 'MM:SS' (para exibir/editar na interface)."""
    total = max(0, int(round(float(seconds))))
    return f"{total // 60:02d}:{total % 60:02d}"


def parse_time_text(text: str, duration: float | None = None) -> float:
    """Aceita 'MM:SS', 'H:MM:SS' ou minutos decimais (ex.: '12.5')."""
    raw = (text or "").strip().replace(",", ".")
    if not raw:
        raise ValueError("Informe um tempo (MM:SS ou minutos).")
    if ":" in raw:
        parts = raw.split(":")
        if len(parts) not in (2, 3):
            raise ValueError(f"Tempo inválido: {text!r} (use MM:SS)")
        try:
            nums = [float(x) for x in parts]
        except ValueError as exc:
            raise ValueError(f"Tempo inválido: {text!r} (use MM:SS)") from exc
        if len(nums) == 2:
            minutes, secs = nums
            seconds = minutes * 60 + secs
        else:
            hours, minutes, secs = nums
            seconds = hours * 3600 + minutes * 60 + secs
    else:
        try:
            seconds = float(raw) * 60.0
        except ValueError as exc:
            raise ValueError(f"Tempo inválido: {text!r} (use MM:SS)") from exc
    if seconds < 0:
        raise ValueError("O tempo não pode ser negativo.")
    if duration and seconds > duration - 0.1:
        raise ValueError(f"Tempo {format_time_text(seconds)} excede a duração do vídeo "
                         f"({format_time_text(duration)}).")
    return seconds


def stratified_positions(count: int, duration: float, rng: random.Random,
                         lo: float = SHOT_START, hi: float = SHOT_END) -> list[float]:
    """Posições em segundos, uma por segmento, garantindo dispersão."""
    if count <= 0 or duration <= 0:
        return []
    span = max(hi - lo, 0.01)
    step = span / count
    times: list[float] = []
    for i in range(count):
        start = lo + i * step
        frac = rng.uniform(start, start + step)
        times.append(max(0.0, min(duration - 0.1, frac * duration)))
    return sorted(times)


# ------------------------------------------------------------- execução
def _jpeg_quality(quality: int) -> int:
    """Converte 1-100 (maior = melhor) para escala q:v do FFmpeg (1-31, menor = melhor).

    100 vira q:v 1 (qualidade máxima, sem compressão extra); 1 vira q:v 31.
    """
    q = int(round(31 - (max(1, min(100, quality)) / 100.0) * 30))
    return max(1, min(31, q))


def _video_filter(width: int) -> str:
    """Filtro de escala: sem largura máxima, mantém a resolução real do vídeo.

    `setsar=1` evita que o FFmpeg redimensione frames anamórficos (SAR != 1)
    para quadrado: a captura fica 1:1 com a resolução codificada do vídeo.
    """
    if width and width > 0:
        # nunca faz upscale
        return f"scale='min({int(width)},iw)':-2,setsar=1"
    return "setsar=1"


def _extract_frame(src: Path, timestamp: float, dest: Path, *, ffmpeg: str,
                   quality: int, width: int,
                   deinterlace: bool = False) -> tuple[bool, str]:
    cmd = [ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
           "-ss", f"{timestamp:.3f}", "-i", str(src), "-frames:v", "1"]
    vf = ("yadif," if deinterlace else "") + _video_filter(width)
    if vf:
        cmd += ["-vf", vf]
    cmd += ["-q:v", str(_jpeg_quality(quality)), "-f", "image2", str(dest)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=120, **hidden_process_kwargs())
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if proc.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
        return False, (proc.stderr or "falha ao extrair frame").strip()[:200]
    return True, ""


def parse_frame_metrics(text: str, window_start: float = 0.0) -> list[FrameSample]:
    """Interpreta a saída de `metadata=print` com blur, cena e YAVG por frame."""
    samples: list[FrameSample] = []
    current: FrameSample | None = None
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        frame_match = _RE_FRAME.match(line)
        if frame_match:
            if current is not None and (
                current.blur is not None or current.brightness is not None
            ):
                samples.append(current)
            try:
                pts = float(frame_match.group(1))
            except ValueError:
                current = None
                continue
            current = FrameSample(time=max(0.0, window_start + pts))
            continue
        if current is None:
            continue
        metric = _RE_METRIC.match(line)
        if not metric:
            continue
        key, raw = metric.group(1), metric.group(2)
        try:
            value = float(raw)
        except ValueError:
            continue
        if key == "blur":
            current.blur = value
        elif key == "scene_score":
            current.scene = value
        elif key == "signalstats.YAVG":
            current.brightness = value
    if current is not None and (
        current.blur is not None or current.brightness is not None
    ):
        samples.append(current)
    return samples


def detect_interlaced(src: Path, duration: float | None = None, *,
                      ffmpeg: str = "ffmpeg", timeout: int = 60) -> bool:
    """Detecta conteúdo entrelaçado real com `idet` (amostra curta do vídeo).

    Retorna False em caso de falha ou dúvida; o chamador só aplica `yadif`
    quando a detecção for positiva.
    """
    start = 0.0
    if duration and duration > 2.0:
        start = max(0.0, min(duration - 1.0, duration * 0.25))
    cmd = [
        ffmpeg, "-hide_banner", "-nostdin", "-nostats", "-loglevel", "info",
        "-ss", f"{start:.3f}", "-t", f"{INTERLACE_SAMPLE_SECONDS:.1f}",
        "-i", str(src), "-an", "-sn", "-dn", "-filter:v", "idet",
        "-f", "null", "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout,
                              **hidden_process_kwargs())
    except (OSError, subprocess.SubprocessError):
        return False
    matches = _RE_IDET_MULTI.findall((proc.stderr or "") + "\n" + (proc.stdout or ""))
    if not matches:
        return False
    tff, bff, progressive, undetermined = (int(v) for v in matches[-1])
    interlaced = tff + bff
    return interlaced > 0 and interlaced > progressive and interlaced >= undetermined


def analyze_window(src: Path, center: float, duration: float, *, ffmpeg: str,
                   search_bounds: tuple[float, float] | None = None,
                   deinterlace: bool = False,
                   timeout: int = 120) -> list[FrameSample]:
    """Analisa um trecho curto em volta de `center` em uma única passada.

    Mede nitidez (`blurdetect`), brilho (`signalstats`) e score de cena para
    escolher o frame mais nítido fora de cortes/transições. Retorna lista vazia
    se o FFmpeg falhar (o chamador cai na extração direta).
    """
    lo = max(0.0, center - ANALYSIS_WINDOW)
    hi = min(max(0.0, duration - 0.1), center + ANALYSIS_WINDOW)
    if search_bounds is not None:
        lo = max(lo, search_bounds[0])
        hi = min(hi, search_bounds[1])
    if hi <= lo:
        return []
    vf = (
        ("yadif," if deinterlace else "")
        + f"scale='min({ANALYSIS_MAX_WIDTH},iw)':-2,"
        "blurdetect,signalstats,select='gte(scene,0)',metadata=print:file=-"
    )
    cmd = [
        ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error",
        "-ss", f"{lo:.3f}", "-t", f"{hi - lo:.3f}", "-i", str(src),
        "-an", "-sn", "-dn", "-vf", vf, "-f", "null", "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout,
                              **hidden_process_kwargs())
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0:
        return []
    return parse_frame_metrics(proc.stdout or "", lo)


def choose_best_frame(samples: Sequence[FrameSample], center: float, *,
                      avoid_black: bool = True,
                      black_threshold: float = 32.0,
                      scene_threshold: float = SCENE_CUT_THRESHOLD
                      ) -> FrameSample | None:
    """Escolhe o frame mais nítido fora de cortes/respeitando o brilho mínimo."""
    if not samples:
        return None
    candidates = [s for s in samples if s.scene < scene_threshold]
    if not candidates:  # tudo parece corte/transição: usa a janela inteira
        candidates = list(samples)
    if avoid_black:
        bright = [s for s in candidates
                  if s.brightness is None or s.brightness >= black_threshold]
        if bright:
            candidates = bright
    def score(sample: FrameSample) -> tuple[float, float, float]:
        blur = sample.blur if sample.blur is not None else float("inf")
        distance = abs(sample.time - center)
        # Penaliza levemente o afastamento do horário pedido: só troca de
        # frame quando a diferença de nitidez compensa sair do ponto sorteado.
        distance_ratio = min(1.0, distance / max(ANALYSIS_WINDOW, 0.001))
        weighted = blur * (1.0 + 0.5 * distance_ratio) if blur != float("inf") else blur
        return (weighted, distance, -(sample.brightness or 0.0))
    return min(candidates, key=score)


def frame_brightness(image: Path, ffmpeg: str = "ffmpeg") -> float | None:
    """Luminância média (YAVG, 16-235). None se não for possível medir."""
    cmd = [ffmpeg, "-hide_banner", "-nostdin", "-i", str(image),
           "-vf", "signalstats,metadata=print", "-f", "null", "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=60, **hidden_process_kwargs())
    except (OSError, subprocess.SubprocessError):
        return None
    match = _RE_YAVG.search(proc.stderr or "") or _RE_YAVG.search(proc.stdout or "")
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def generate_screenshots(
    files: Sequence[Path],
    output_dir: Path,
    *,
    count: int = 6,
    quality: int = 100,
    width: int = 0,
    ffmpeg: str = "ffmpeg",
    ffprobe: str = "ffprobe",
    name_prefix: str = "shot",
    seed: int | None = None,
    avoid_black: bool = True,
    black_threshold: float = 32.0,
    max_attempts: int = 5,
    overwrite: bool = True,
    on_progress: ProgressFn | None = None,
    cancel: threading.Event | None = None,
    range_start: float = SHOT_START,
    range_end: float = SHOT_END,
    shot_plan: Sequence[tuple[Path, float | None]] | None = None,
) -> list[ScreenshotResult]:
    """Gera imagens distribuídas entre os arquivos em `files`.

    - `width`: largura máxima em pixels; 0 (padrão) mantém a resolução original
      do vídeo (nunca faz upscale).
    - `range_start`/`range_end`: fração (0..1) do vídeo para sortear posições
      (padrão 10%–90%).
    - `shot_plan`: plano explícito `[(arquivo, tempo_em_segundos_ou_None)]`.
      Tempo `None` é sorteado dentro do intervalo informado; tempos explícitos
      são usados como estão (limitados à duração real).
    """
    files = [Path(f) for f in files if Path(f).is_file()]
    output_dir = Path(output_dir)
    results: list[ScreenshotResult] = []
    if not files and not shot_plan:
        return results
    if shot_plan is None and count <= 0:
        return results
    lo = max(0.0, min(1.0, float(range_start)))
    hi = max(0.0, min(1.0, float(range_end)))
    if hi <= lo:
        raise ValueError("Intervalo de tempo inválido: o fim deve ser maior que o início.")

    rng = random.Random(seed)
    if shot_plan is not None:
        base_plan = [(Path(p), (float(t) if t is not None else None)) for p, t in shot_plan]
        explicit_flags = [t is not None for _, t in base_plan]
    else:
        base_plan = []
        for src, n in allocate_shots(files, count, rng):
            base_plan.extend([(src, None)] * n)
        explicit_flags = [False] * len(base_plan)
    total = len(base_plan)
    if total == 0:
        return results

    output_dir.mkdir(parents=True, exist_ok=True)

    # limpa imagens antigas com o mesmo prefixo para não sobrar lixo ao regerar
    stale = sorted(output_dir.glob(f"{name_prefix}-*.jpg"))
    if overwrite:
        for old in stale:
            if not any(re.fullmatch(re.escape(f"{name_prefix}-{i:02d}.jpg"), old.name)
                       for i in range(1, total + 1)):
                old.unlink(missing_ok=True)

    dur_cache: dict[Path, float | None] = {}
    interlace_cache: dict[Path, bool] = {}

    def duration_of(path: Path) -> float | None:
        if path not in dur_cache:
            dur_cache[path] = probe_duration(path, ffprobe)
        return dur_cache[path]

    def deinterlace_of(path: Path, duration: float | None) -> bool:
        if path not in interlace_cache:
            interlace_cache[path] = detect_interlaced(path, duration, ffmpeg=ffmpeg)
        return interlace_cache[path]

    # posições None: uma por segmento, sorteadas dentro do intervalo pedido
    entries = list(base_plan)
    pending: dict[Path, list[int]] = {}
    for idx, (src, ts) in enumerate(entries):
        if ts is None:
            pending.setdefault(src, []).append(idx)
    for src, indices in pending.items():
        duration = duration_of(src)
        if not duration or duration <= 0:
            continue  # será reportado como erro na execução
        times = stratified_positions(len(indices), duration, rng, lo, hi)
        for idx, tm in zip(indices, times):
            entries[idx] = (src, tm)

    for shot_index, (src, planned_time) in enumerate(entries, start=1):
        target = output_dir / f"{name_prefix}-{shot_index:02d}.jpg"
        duration = duration_of(src)
        if planned_time is None or not duration or duration <= 0:
            results.append(ScreenshotResult(
                target, src, 0.0, "error",
                "Duração não identificada; arquivo inválido."))
            if on_progress:
                on_progress(shot_index, total, f"Erro: {src.name}")
            continue
        base_time = max(0.0, min(duration - 0.1, float(planned_time)))
        if cancel is not None and cancel.is_set():
            results.append(ScreenshotResult(target, src, base_time, "cancelled",
                                            "Cancelado pelo usuário."))
            if on_progress:
                on_progress(shot_index, total, "Cancelado")
            continue

        bounds: tuple[float, float] | None = None
        if not explicit_flags[shot_index - 1]:
            bounds = (max(0.0, lo * duration), min(max(0.0, duration - 0.1), hi * duration))
        deinterlace = deinterlace_of(src, duration)
        result = _capture_one(src, target, base_time, duration, rng, ffmpeg=ffmpeg,
                              quality=quality, width=width, avoid_black=avoid_black,
                              black_threshold=black_threshold, max_attempts=max_attempts,
                              search_bounds=bounds, deinterlace=deinterlace)
        results.append(result)
        if on_progress:
            state = "OK" if result.status == "ok" else "Erro"
            on_progress(shot_index, total, f"{state}: {target.name} ({src.name})")
    return results


def _capture_one(src: Path, target: Path, planned_time: float, duration: float,
                 rng: random.Random, *, ffmpeg: str, quality: int, width: int,
                 avoid_black: bool, black_threshold: float,
                 max_attempts: int,
                 search_bounds: tuple[float, float] | None = None,
                 deinterlace: bool = False) -> ScreenshotResult:
    tmp = target.with_name(target.stem + ".part.jpg")
    tmp.unlink(missing_ok=True)
    last_brightness: float | None = None
    last_time = planned_time

    attempts = max(1, max_attempts) if avoid_black else 1
    for attempt in range(attempts):
        if attempt == 0:
            center = planned_time
            bounds = search_bounds
        else:
            center = rng.uniform(
                max(0.0, planned_time - duration * 0.08),
                min(duration - 0.1, planned_time + duration * 0.08),
            )
            bounds = None
        samples = analyze_window(src, center, duration, ffmpeg=ffmpeg,
                                 search_bounds=bounds, deinterlace=deinterlace)
        chosen = choose_best_frame(samples, center, avoid_black=avoid_black,
                                   black_threshold=black_threshold) if samples else None
        if chosen is not None:
            timestamp = chosen.time
            if (avoid_black and chosen.brightness is not None
                    and chosen.brightness < black_threshold
                    and attempt < attempts - 1):
                log.debug("Frame escuro (YAVG=%.1f) em %s @ %.2fs; tentando outra posição",
                          chosen.brightness, src.name, timestamp)
                continue
        else:
            timestamp = center
        ok, err = _extract_frame(src, timestamp, tmp, ffmpeg=ffmpeg, quality=quality,
                                 width=width, deinterlace=deinterlace)
        if not ok:
            tmp.unlink(missing_ok=True)
            return ScreenshotResult(target, src, timestamp, "error", err)
        last_time = timestamp
        if chosen is not None:
            last_brightness = chosen.brightness
        else:
            last_brightness = frame_brightness(tmp, ffmpeg) if avoid_black else None
        if not avoid_black or last_brightness is None or last_brightness >= black_threshold:
            break
        if attempt == attempts - 1:
            # última tentativa: mantém o frame (com aviso) para não perder a imagem
            break
        log.debug("Frame escuro (YAVG=%.1f) em %s @ %.2fs; tentando outra posição",
                  last_brightness, src.name, timestamp)
        tmp.unlink(missing_ok=True)

    if not tmp.exists():
        return ScreenshotResult(target, src, last_time, "error", "Não foi possível extrair o frame na posição escolhida.")

    try:
        os.replace(tmp, target)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        return ScreenshotResult(target, src, last_time, "error", f"Falha ao salvar: {exc}")

    warning = ""
    if avoid_black and last_brightness is not None and last_brightness < black_threshold:
        warning = f"Possível tela preta (brilho {last_brightness:.0f})."
    return ScreenshotResult(target, src, last_time, "ok", warning, last_brightness)


# ------------------------------------------------------ atalhos por tipo
def generate_for_season(
    episodes: Sequence[Path],
    media_folder: str | Path,
    *,
    series: str,
    season: int,
    root: str | Path | None = None,
    **kwargs,
) -> list[ScreenshotResult]:
    """Screenshots de temporada (série): 6 imagens sorteadas entre episódios."""
    root_path = resolve_screenshots_root(root)
    ensure_outside_media(root_path, Path(media_folder))
    out_dir = output_dir_for(root_path, series=series, season=season)
    ensure_outside_media(out_dir, Path(media_folder))
    kwargs.setdefault("count", 6)
    return generate_screenshots(
        episodes, out_dir,
        name_prefix=name_prefix_for(series=series, season=season), **kwargs,
    )


def generate_for_movie(
    movie_file: str | Path,
    *,
    title: str | None = None,
    root: str | Path | None = None,
    **kwargs,
) -> list[ScreenshotResult]:
    """6 screenshots ao longo de um filme, em pasta própria fora da pasta do vídeo."""
    movie_file = Path(movie_file)
    movie_title = title or movie_file.stem
    root_path = resolve_screenshots_root(root)
    ensure_outside_media(root_path, movie_file.parent)
    out_dir = output_dir_for(root_path, movie=movie_title)
    ensure_outside_media(out_dir, movie_file.parent)
    kwargs.setdefault("count", 6)
    return generate_screenshots(
        [movie_file], out_dir,
        name_prefix=name_prefix_for(movie=movie_title), **kwargs,
    )
