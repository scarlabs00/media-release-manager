"""Padrões de nomenclatura: presets, inferência a partir de exemplo e prévia."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from utils.helpers import VIDEO_EXTENSIONS, sanitize_filename

DEFAULT_TEMPLATE = "{series}.S{season:02d}E{episode:02d}{tags}"
FOLDER_DEFAULT_TEMPLATE = "{series}.S{season:02d}{tags}"

PRESETS: list[tuple[str, str]] = [
    ("P2P / tracker privado (padrão)", "{series}.S{season:02d}E{episode:02d}{tags}"),
    ("Com espaços e traço", "{series} - S{season:02d}E{episode:02d}{tags}"),
    ("Formato NxNN", "{series}.{season:02d}x{episode:02d}{tags}"),
    ("Com título do episódio", "{series}.S{season:02d}E{episode:02d}.{title}{tags}"),
]

PLACEHOLDERS = ("{series}", "{season:02d}", "{episode:02d}", "{tags}", "{title}")

_RE_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RE_SXXEXX = re.compile(r"(?i)(?P<sep>[ ._\-]*)[sS](?P<s>\d{1,2})[ ._\-]?[eE](?P<e>\d{1,3})")
_RE_NXNN = re.compile(r"(?P<sep>[ ._\-]*)(?P<s>\d{1,2})x(?P<e>\d{1,3})", re.IGNORECASE)
_RE_SEASON_ONLY = re.compile(r"(?P<sep>[ ._\-]*)[sS](?P<s>\d{1,2})(?!\d)")


def _tag_suffix(tags: str) -> str:
    """Normaliza o bloco de tags preservando o separador escolhido (., _ ou ' - ')."""
    raw = (tags or "").strip()
    if not raw:
        return ""
    sep_match = re.match(r"^([.\-_ ]+)", raw)
    if not sep_match:
        return f".{raw}"
    sep = sep_match.group(1).strip()
    rest = raw[sep_match.end():]
    if sep == "-":
        return f" - {rest}"
    if sep == "_":
        return f"_{rest}"
    return f".{rest}"


def _clean_generated(raw: str) -> str:
    """Remove caracteres inválidos, segmentos vazios e espaços duplicados."""
    raw = _RE_ILLEGAL.sub("", raw)
    segments = [s.strip() for s in raw.split(".")]
    name = ".".join(s for s in segments if s)
    name = re.sub(r"\s{2,}", " ", name).strip(" .-")
    name = sanitize_filename(name)
    if not name:
        raise ValueError("Nome gerado ficou vazio.")
    return name


def _format_template(template: str, fields: dict[str, object]) -> str:
    try:
        return template.format(**fields)
    except KeyError as exc:
        raise ValueError(f"Placeholder desconhecido no template: {exc}") from exc
    except (ValueError, IndexError) as exc:
        raise ValueError(f"Template inválido: {exc}") from exc


def render_name(
    *,
    series: str,
    season: int | None,
    episode: int | None,
    template: str = DEFAULT_TEMPLATE,
    tags: str = "",
    title: str = "",
    extension: str = ".mkv",
) -> str:
    """Monta o nome final a partir do template, limpando separadores e caracteres inválidos."""
    if episode is None:
        raise ValueError("Episódio sem número.")
    if not series or not series.strip():
        raise ValueError("Nome da série não definido.")
    if season is None:
        raise ValueError("Temporada não definida.")
    fields = {
        "series": series.strip(),
        "season": int(season),
        "episode": int(episode),
        "tags": _tag_suffix(tags),
        "title": (title or "").strip(),
    }
    name = _clean_generated(_format_template(template, fields))
    ext = extension if extension.startswith(".") else f".{extension}"
    return f"{name}{ext.lower()}"


def render_folder_name(
    *,
    series: str,
    season: int | None,
    tags: str = "",
    template: str = FOLDER_DEFAULT_TEMPLATE,
) -> str:
    """Nome da pasta da temporada (uma temporada por torrent), ex.:
    'Serie.S03.720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup'.
    """
    if not series or not series.strip():
        raise ValueError("Nome da série não definido.")
    if season is None:
        raise ValueError("Temporada não definida.")
    fields = {
        "series": series.strip(),
        "season": int(season),
        "tags": _tag_suffix(tags),
    }
    return _clean_generated(_format_template(template, fields))


def _strip_extension(name: str) -> str:
    """Remove a extensão só quando ela é de vídeo (evita cortar '.DUAL-NoGroup')."""
    path = Path(name)
    if path.suffix and path.suffix.lower() in VIDEO_EXTENSIONS:
        return path.stem
    return name


def infer_pattern(example: str) -> tuple[str, str]:
    """Deriva (template, tags) a partir de um nome de arquivo de exemplo.

    Exemplo: 'Serie.S01E01.720p.WEB-DL.H.264.DUAL-Grupo.mkv'
      -> ('{series}.S{season:02d}E{episode:02d}{tags}',
          '720p.WEB-DL.H.264.DUAL-Grupo')

    Também aceita o nome sem extensão:
      'Serie.S03E17.720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup'
    """
    name = example.strip()
    if not name:
        raise ValueError("Informe um exemplo de nome de arquivo.")
    stem = _strip_extension(name)
    if not stem:
        raise ValueError("Exemplo inválido.")

    m = _RE_SXXEXX.search(stem)
    style = "S{season:02d}E{episode:02d}"
    if not m:
        m = _RE_NXNN.search(stem)
        style = "{season:02d}x{episode:02d}"
    if not m:
        # Exemplo de pasta/temporada, sem episódio: Serie.S03.TAGS
        m = _RE_SEASON_ONLY.search(stem)
        style = "S{season:02d}E{episode:02d}"
    if not m:
        raise ValueError(
            "Não encontrei S01E01, 01x01 ou S01 no exemplo. "
            "Use algo como: Serie.S01E01.720p.WEB-DL.mkv ou Serie.S01.720p.WEB-DL"
        )

    prefix = stem[: m.start()].strip()
    series_sep = m.group("sep") or "."
    if not series_sep.strip():  # separador só com espaços
        series_sep = " - " if prefix.endswith("-") else "."
        prefix = prefix.rstrip(" -")

    tail = stem[m.end():]
    sep_tags = re.match(r"^([.\-_ ]+)", tail)
    remainder = tail[sep_tags.end():].strip() if sep_tags else tail.strip()
    if not remainder:
        tags = ""
    elif sep_tags and sep_tags.group(1).strip() == "-":
        tags = f" - {remainder}"
    elif sep_tags and sep_tags.group(1).strip() == "_":
        tags = f"_{remainder}"
    else:
        tags = remainder
    template = "{series}" + series_sep + style + "{tags}"
    return template, tags


@dataclass(frozen=True)
class ExamplePattern:
    """Padrão extraído de um nome de exemplo (template + dados da série/episódio)."""
    template: str
    tags: str
    series: str
    season: int | None
    episode: int | None
    extension: str


def parse_example(example: str) -> ExamplePattern:
    """Extrai template, tags, série, temporada e episódio de um nome de exemplo.

    Exemplo: 'Serie.S03E17.720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup'
      -> series='Serie', season=3, episode=17,
         tags='720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup',
         template='{series}.S{season:02d}E{episode:02d}{tags}'
    """
    template, tags = infer_pattern(example)
    name = example.strip()
    stem = _strip_extension(name)
    m = (_RE_SXXEXX.search(stem) or _RE_NXNN.search(stem)
         or _RE_SEASON_ONLY.search(stem))
    assert m is not None  # infer_pattern já validou
    prefix = stem[: m.start()].strip()
    series = prefix.rstrip(" ._-").strip()
    # remove separador de espaço/traço que antecede o SxxExx/Sxx
    series = re.sub(r"\s+-$", "", series).strip(" ._-")
    season = int(m.group("s"))
    episode_raw = m.groupdict().get("e")
    episode = int(episode_raw) if episode_raw else None
    path = Path(name)
    ext = path.suffix.lower() if path.suffix.lower() in VIDEO_EXTENSIONS else ""
    return ExamplePattern(template=template, tags=tags, series=series,
                          season=season, episode=episode, extension=ext)


def resolve_example_season(pattern: ExamplePattern, scan_season: int | None) -> int | None:
    """Temporada efetiva ao aplicar um exemplo: a da pasta analisada tem prioridade.

    O exemplo (ex.: um release da S07) serve para extrair template e tags; se a
    temporada analisada já é conhecida (ex.: pasta 's08'), ela não deve ser
    sobrescrita pela temporada do exemplo.
    """
    return scan_season if scan_season is not None else pattern.season


def preview_example(template: str, tags: str = "", *, series: str = "Serie",
                    season: int = 1, episode: int = 1, title: str = "Piloto",
                    extension: str = ".mkv") -> str:
    """Prévia do padrão usando valores de exemplo (para exibir na interface)."""
    return render_name(series=series, season=season, episode=episode,
                       template=template, tags=tags, title=title, extension=extension)


def preset_names() -> list[str]:
    return [name for name, _ in PRESETS]


def preset_template(label: str) -> str:
    for name, template in PRESETS:
        if name == label:
            return template
    return DEFAULT_TEMPLATE
