"""Exportação de relatórios (TXT, CSV, JSON) a partir do histórico."""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from utils.logger import redact

FIELDS = [
    "id", "created_at", "series", "season", "folder", "episode_count",
    "action", "status", "torrent_name", "details", "errors",
]


def _safe_row(row: dict[str, Any]) -> dict[str, Any]:
    out = {k: row.get(k) for k in FIELDS}
    for key in ("details", "errors", "folder"):
        if isinstance(out.get(key), str):
            out[key] = redact(out[key])
    return out


def export_report(rows: list[dict[str, Any]], path: str | Path, fmt: str | None = None) -> Path:
    path = Path(path)
    fmt = (fmt or path.suffix.lstrip(".") or "txt").lower()
    path.parent.mkdir(parents=True, exist_ok=True)
    safe = [_safe_row(r) for r in rows]

    if fmt == "json":
        path.write_text(json.dumps(safe, ensure_ascii=False, indent=2), encoding="utf-8")
    elif fmt == "csv":
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(safe)
    elif fmt == "txt":
        lines = ["Media Release Manager - Relatório de operações", "=" * 52, ""]
        for r in safe:
            lines.append(f"[{r['id']}] {r['created_at']} | {r['action']} | {r['status']}")
            lines.append(f"  Série: {r['series'] or '—'} | Temporada: {r['season'] or '—'} | Episódios: {r['episode_count']}")
            lines.append(f"  Pasta: {r['folder'] or '—'}")
            if r["torrent_name"]:
                lines.append(f"  Torrent: {r['torrent_name']}")
            if r["errors"] and r["errors"] != "[]":
                lines.append(f"  Erros/avisos: {r['errors']}")
            lines.append("")
        path.write_text("\n".join(lines), encoding="utf-8")
    else:
        raise ValueError(f"Formato não suportado: {fmt}")
    return path
