"""Persistência de histórico de operações em SQLite (thread-safe por conexão)."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from utils.helpers import db_path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS history (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at      TEXT NOT NULL,
    series          TEXT,
    season          INTEGER,
    folder          TEXT,
    episode_count   INTEGER DEFAULT 0,
    action          TEXT NOT NULL,
    status          TEXT NOT NULL,
    torrent_name    TEXT,
    details         TEXT,
    errors          TEXT
);
CREATE INDEX IF NOT EXISTS idx_history_created ON history(created_at DESC);
"""


class Database:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _session(self) -> Iterator[sqlite3.Connection]:
        """Conexão curta: transação confirmada e conexão sempre fechada."""
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._session() as conn:
            conn.executescript(_SCHEMA)

    def add_history(
        self,
        action: str,
        status: str,
        *,
        series: str | None = None,
        season: int | None = None,
        folder: str | None = None,
        episode_count: int = 0,
        torrent_name: str | None = None,
        details: Any = None,
        errors: list[str] | None = None,
    ) -> int:
        payload = (
            datetime.now().isoformat(timespec="seconds"),
            series,
            season,
            folder,
            episode_count,
            action,
            status,
            torrent_name,
            json.dumps(details, ensure_ascii=False, default=str) if details is not None else None,
            json.dumps(errors or [], ensure_ascii=False),
        )
        with self._session() as conn:
            cur = conn.execute(
                "INSERT INTO history (created_at, series, season, folder, episode_count,"
                " action, status, torrent_name, details, errors)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                payload,
            )
            return int(cur.lastrowid)

    def list_history(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._session() as conn:
            rows = conn.execute(
                "SELECT * FROM history ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def get_history(self, entry_id: int) -> dict[str, Any] | None:
        with self._session() as conn:
            row = conn.execute("SELECT * FROM history WHERE id = ?", (entry_id,)).fetchone()
        return dict(row) if row else None

    def clear_history(self) -> None:
        with self._session() as conn:
            conn.execute("DELETE FROM history")
