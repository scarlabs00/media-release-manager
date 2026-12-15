"""Logging com rotação de arquivo e redação de dados sensíveis (passkey)."""
from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

from utils.helpers import logs_dir

_SENSITIVE = re.compile(
    r"(passkey|announce|token|api[_-]?key)(\s*[=:]\s*|[=/])[^\s&'\"|]+",
    re.IGNORECASE,
)

_configured = False


class SensitiveDataFilter(logging.Filter):
    """Evita que passkey/tracker apareça em logs e relatórios."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if record.args:
            record.args = tuple(
                redact(a) if isinstance(a, str) else a for a in record.args
            )
        return True


def redact(text: str) -> str:
    return _SENSITIVE.sub(lambda m: f"{m.group(1)}{m.group(2)}***", text)


def get_logger(name: str = "mrm") -> logging.Logger:
    global _configured
    logger = logging.getLogger(name)
    if _configured:
        return logger

    logger.setLevel(logging.DEBUG)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    log_file = logs_dir() / "app.log"

    fh = RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    fh.addFilter(SensitiveDataFilter())
    fh.setLevel(logging.DEBUG)

    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    sh.addFilter(SensitiveDataFilter())
    sh.setLevel(logging.INFO)

    logger.addHandler(fh)
    logger.addHandler(sh)
    logger.propagate = False
    _configured = True
    return logger
