"""Scanner de temporada: identifica série, temporada, episódios e anomalias."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from utils.helpers import VIDEO_EXTENSIONS, normalize_title
from utils.logger import get_logger

log = get_logger("scanner")

# --- Regex de episódio (ordem de prioridade) ---
_RE_SXXEXX = re.compile(r"[sS](\d{1,2})[ ._-]?[eE](\d{1,3})")
_RE_NXNN = re.compile(r"(?<!\d)(\d{1,2})x(\d{1,3})(?!\d)")
_RE_TEMP_EP = re.compile(
    r"temporada[ ._-]?(\d{1,2}).*?(?:epis[oó]dio|ep|cap)[ ._-]?(\d{1,3})", re.IGNORECASE
)
_RE_EP_ONLY = re.compile(r"(?:\b|[-_ .])(?:epis[oó]dio|ep|cap|e)[ ._-]?(\d{1,3})(?!\d)", re.IGNORECASE)
_RE_DASH_EP = re.compile(r"\s-\s(\d{1,3})\s-")

# --- Regex de temporada em nome de pasta ---
_RE_DIR_SEASON = re.compile(
    r"(?:temporada|season|temp)[ ._-]?(\d{1,2})(?!\d)|\bS(\d{1,2})\b|\((\d{1,2})[ªa]?\s*temporada\)",
    re.IGNORECASE,
)

# Ruído a remover para extrair o nome da série de um nome de arquivo
_RE_NOISE_FROM = re.compile(r"[sS]\d{1,2}[ ._-]?[eE]\d{1,3}.*$")

# Tokens de release que não fazem parte do nome da série
_RE_RELEASE_NOISE = re.compile(
    r"\b(?:\d{3,4}p|4k|uhd|hdr10?|dv|web[ .-]?dl|webrip|web|bluray|blu[ .-]?ray|brrip|"
    r"hdtv|dvdrip|x264|x265|h[ .-]?26[45]|hevc|avc|aac|ac3|eac3|ddp?\d?(?:\.\d)?|"
    r"dual|dublado|legendado|10bit|8bit|proper|repack)\b",
    re.IGNORECASE,
)


def _clean_series_name(text: str) -> str:
    text = normalize_title(_RE_DIR_SEASON.sub(" ", text))
    text = re.sub(r"[\[(].*?[\])]", " ", text)
    text = _RE_RELEASE_NOISE.sub(" ", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip(" -")


@dataclass
class Episode:
    path: Path
    size: int
    season: int | None
    episode: int | None
    title: str | None = None
    source: str = ""  # qual regex identificou

    @property
    def extension(self) -> str:
        return self.path.suffix.lower()

    @property
    def label(self) -> str:
        if self.season is not None and self.episode is not None:
            return f"S{self.season:02d}E{self.episode:02d}"
        if self.episode is not None:
            return f"E{self.episode:02d}"
        return "?"


@dataclass
class SeasonScan:
    folder: Path
    series: str | None
    season: int | None
    episodes: list[Episode] = field(default_factory=list)
    duplicates: dict[int, list[Path]] = field(default_factory=dict)
    unparsed: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def sorted_episodes(self) -> list[Episode]:
        return sorted(
            self.episodes,
            key=lambda e: (e.season or 0, e.episode if e.episode is not None else 10**6, e.path.name),
        )


def parse_episode(filename: str) -> tuple[int | None, int | None, str]:
    stem = Path(filename).stem
    for m in _RE_SXXEXX.finditer(stem):
        return int(m.group(1)), int(m.group(2)), "SxxExx"
    m = _RE_NXNN.search(stem)
    if m:
        return int(m.group(1)), int(m.group(2)), "NxNN"
    m = _RE_TEMP_EP.search(stem)
    if m:
        return int(m.group(1)), int(m.group(2)), "Temporada/Ep"
    m = _RE_DASH_EP.search(stem) or _RE_EP_ONLY.search(stem)
    if m:
        return None, int(m.group(1)), "Ep"
    return None, None, ""


def parse_season_from_name(name: str) -> int | None:
    m = _RE_DIR_SEASON.search(name)
    if not m:
        return None
    for g in m.groups():
        if g:
            return int(g)
    return None


def guess_series_from_folder(folder: Path) -> str | None:
    name = folder.name.strip()
    # Pasta "Temporada 1" / "Season 1" não contém nome de série
    if re.fullmatch(r"(?:temporada|season|temp)[ ._-]?\d{1,2}", name, re.IGNORECASE):
        return None
    return _clean_series_name(name) or None


def guess_series_from_filenames(paths: list[Path]) -> str | None:
    counts: Counter[str] = Counter()
    for p in paths:
        stem = p.stem
        m = _RE_SXXEXX.search(stem) or _RE_NXNN.search(stem)
        prefix = stem[: m.start()] if m else _RE_NOISE_FROM.sub("", stem)
        candidate = _clean_series_name(prefix)
        if candidate:
            counts[candidate] += 1
    return counts.most_common(1)[0][0] if counts else None


def scan_folder(
    folder: str | Path,
    *,
    recursive: bool = False,
    min_size: int = 0,
    series_override: str | None = None,
    season_override: int | None = None,
) -> SeasonScan:
    folder = Path(folder)
    if not folder.is_dir():
        raise NotADirectoryError(f"Pasta inválida: {folder}")

    files = [
        p for p in (folder.rglob("*") if recursive else folder.iterdir())
        if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
    ]
    files.sort(key=lambda p: p.name.lower())

    scan = SeasonScan(folder=folder, series=None, season=None)
    scan.series = series_override or guess_series_from_folder(folder) or guess_series_from_filenames(files)
    scan.season = season_override if season_override is not None else parse_season_from_name(folder.name)

    by_ep: dict[int, list[Path]] = {}
    for path in files:
        size = path.stat().st_size
        if min_size and size < min_size:
            scan.warnings.append(f"Ignorado (muito pequeno, {size} bytes): {path.name}")
            scan.unparsed.append(path)
            continue
        season, ep, source = parse_episode(path.name)
        if ep is None:
            scan.unparsed.append(path)
            scan.warnings.append(f"Número de episódio não identificado: {path.name}")
            continue
        if season is not None and scan.season is not None and season != scan.season:
            scan.warnings.append(
                f"{path.name}: temporada do arquivo (S{season:02d}) difere da pasta (S{scan.season:02d})"
            )
        ep_obj = Episode(path=path, size=size, season=season if season is not None else scan.season,
                         episode=ep, source=source)
        scan.episodes.append(ep_obj)
        by_ep.setdefault(ep, []).append(path)

    for ep, paths in by_ep.items():
        if len(paths) > 1:
            scan.duplicates[ep] = paths
            scan.warnings.append(
                f"Episódio E{ep:02d} duplicado: " + ", ".join(p.name for p in paths)
            )

    if not scan.series:
        scan.warnings.append("Nome da série não identificado; configure manualmente.")
    if scan.season is None and scan.episodes:
        seasons = {e.season for e in scan.episodes if e.season is not None}
        scan.season = next(iter(seasons)) if len(seasons) == 1 else None
    if not scan.episodes:
        scan.warnings.append("Nenhum episódio reconhecido na pasta.")

    log.info("Scan %s: %d episódios, %d avisos", folder, len(scan.episodes), len(scan.warnings))
    return scan
