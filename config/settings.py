"""Gerenciamento de configurações: defaults do projeto + overrides do usuário."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from utils.helpers import default_config_path, user_settings_path
from utils.logger import get_logger

log = get_logger("settings")


class Settings:
    """Carrega defaults.json e mescla com o settings.json do usuário."""

    def __init__(self) -> None:
        self._defaults: dict[str, Any] = {}
        self._data: dict[str, Any] = {}
        self.load()

    def load(self) -> None:
        self._defaults = self._read_json(default_config_path(), {})
        user = self._read_json(user_settings_path(), {})
        self._data = {**self._defaults, **user}

    @staticmethod
    def _read_json(path: Path, fallback: dict[str, Any]) -> dict[str, Any]:
        try:
            if path.is_file():
                return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("Falha ao ler %s: %s", path, exc)
        return dict(fallback)

    def save(self) -> None:
        """Escrita atômica para não corromper o arquivo em caso de queda."""
        target = user_settings_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        only_overrides = {k: v for k, v in self._data.items() if self._defaults.get(k) != v}
        fd, tmp = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(only_overrides, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, target)
        except OSError as exc:
            log.error("Falha ao salvar configurações: %s", exc)
            Path(tmp).unlink(missing_ok=True)
            raise

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        if key not in self._defaults:
            log.warning("Chave de configuração desconhecida: %s", key)
        self._data[key] = value

    def as_dict(self) -> dict[str, Any]:
        return dict(self._data)

    def reset(self) -> None:
        self._data = dict(self._defaults)
        self.save()
