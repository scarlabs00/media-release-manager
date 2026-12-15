"""Ponto de entrada do Media Release Manager."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from utils.logger import get_logger  # noqa: E402


def main() -> int:
    log = get_logger("main")
    try:
        from interface.app import MSMApp
    except ImportError as exc:
        log.error("Dependências de interface ausentes: %s", exc)
        print("Instale as dependências: pip install -r requirements.txt", file=sys.stderr)
        return 1
    app = MSMApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
