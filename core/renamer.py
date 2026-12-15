"""Renomeação de episódios: monta nomes a partir de template, valida e aplica."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from core.naming import (
    DEFAULT_TEMPLATE,
    FOLDER_DEFAULT_TEMPLATE,
    render_folder_name,
    render_name,
)
from core.scanner import Episode, SeasonScan
from utils.logger import get_logger

log = get_logger("renamer")


@dataclass
class RenamePair:
    old: Path
    new: Path
    status: str = "ok"  # ok | conflict | same | error
    message: str = ""

    @property
    def changes(self) -> bool:
        return self.old.name != self.new.name


@dataclass
class RenamePlan:
    pairs: list[RenamePair] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def actionable(self) -> list[RenamePair]:
        return [p for p in self.pairs if p.status == "ok" and p.changes]

    @property
    def has_conflicts(self) -> bool:
        return any(p.status == "conflict" for p in self.pairs)


def build_name(
    episode: Episode,
    series: str,
    season: int | None,
    template: str = DEFAULT_TEMPLATE,
    tags: str = "",
) -> str:
    """Gera o nome completo (com extensão). Lança ValueError se não for possível."""
    if episode.episode is None:
        raise ValueError(f"Episódio sem número: {episode.path.name}")
    season_value = episode.season if episode.season is not None else season
    return render_name(
        series=series,
        season=season_value,
        episode=episode.episode,
        template=template,
        tags=tags,
        title=episode.title or "",
        extension=episode.extension,
    )


def plan_renames(
    scan: SeasonScan,
    *,
    series: str | None = None,
    season: int | None = None,
    template: str = DEFAULT_TEMPLATE,
    tags: str = "",
    destination: Path | None = None,
) -> RenamePlan:
    series = (series if series is not None else scan.series) or ""
    season = season if season is not None else scan.season
    dest_dir = Path(destination) if destination else None
    plan = RenamePlan()

    source_paths = {e.path.resolve() for e in scan.episodes}
    seen_targets: dict[Path, Path] = {}

    for ep in scan.sorted_episodes():
        try:
            new_name = build_name(ep, series, season, template, tags)
        except ValueError as exc:
            plan.pairs.append(RenamePair(ep.path, ep.path, "error", str(exc)))
            plan.errors.append(f"{ep.path.name}: {exc}")
            continue
        new_path = (dest_dir or ep.path.parent) / new_name

        if new_path == ep.path:
            plan.pairs.append(RenamePair(ep.path, new_path, "same", "Nome já está no padrão"))
            continue

        resolved = new_path.resolve()
        if resolved in seen_targets:
            plan.pairs.append(
                RenamePair(ep.path, new_path, "conflict",
                           f"Destino duplicado no lote (também de {seen_targets[resolved].name})")
            )
            continue
        seen_targets[resolved] = ep.path

        if new_path.exists() and resolved not in source_paths:
            plan.pairs.append(RenamePair(ep.path, new_path, "conflict", "Arquivo de destino já existe"))
            continue
        if new_path.exists() and resolved in source_paths:
            # Alvo é outro arquivo do lote: conflito de cadeia não é seguro sem planejamento
            plan.pairs.append(
                RenamePair(ep.path, new_path, "conflict", "Destino é outro arquivo do lote")
            )
            continue

        plan.pairs.append(RenamePair(ep.path, new_path, "ok"))

    return plan


def plan_folder_rename(
    folder: Path,
    *,
    series: str | None,
    season: int | None,
    tags: str = "",
    template: str = FOLDER_DEFAULT_TEMPLATE,
) -> RenamePair:
    """Planeja a renomeação da pasta da temporada (ex.: Serie.S03.720p...DUAL-NoGroup).

    A pasta só é renomeada depois dos arquivos (para os caminhos antigos do plano
    continuarem válidos). Nunca sobrescreve outra pasta existente.
    """
    folder = Path(folder)
    try:
        new_name = render_folder_name(series=series or "", season=season,
                                      tags=tags, template=template)
    except ValueError as exc:
        return RenamePair(folder, folder, "error", str(exc))
    new_path = folder.parent / new_name
    if new_path == folder:
        return RenamePair(folder, new_path, "same", "Pasta já está no padrão")
    if new_path.exists():
        return RenamePair(folder, new_path, "conflict", "Pasta de destino já existe")
    return RenamePair(folder, new_path, "ok")


def apply_folder_rename(pair: RenamePair, *, dry_run: bool = False) -> dict[str, str]:
    """Aplica a renomeação da pasta da temporada (reaproveita apply_plan)."""
    results = apply_plan(RenamePlan(pairs=[pair]), dry_run=dry_run)
    if pair.status not in ("ok",) and not results:
        results.append({"old": str(pair.old), "new": str(pair.new),
                        "status": pair.status, "message": pair.message})
    return results[0] if results else {"old": str(pair.old), "new": str(pair.new),
                                       "status": pair.status, "message": pair.message}


def apply_plan(plan: RenamePlan, *, dry_run: bool = False) -> list[dict[str, str]]:
    """Aplica renomeações válidas. Nunca sobrescreve arquivos existentes."""
    results: list[dict[str, str]] = []
    for pair in plan.actionable:
        if pair.new.exists():
            results.append({"old": str(pair.old), "new": str(pair.new), "status": "conflict",
                            "message": "Destino surgiu durante a operação"})
            continue
        if dry_run:
            results.append({"old": str(pair.old), "new": str(pair.new), "status": "dry-run"})
            continue
        try:
            pair.new.parent.mkdir(parents=True, exist_ok=True)
            pair.old.rename(pair.new)
            results.append({"old": str(pair.old), "new": str(pair.new), "status": "ok"})
            log.info("Renomeado: %s -> %s", pair.old.name, pair.new.name)
        except OSError as exc:
            results.append({"old": str(pair.old), "new": str(pair.new), "status": "error",
                            "message": str(exc)})
            log.error("Erro ao renomear %s: %s", pair.old, exc)
    return results
