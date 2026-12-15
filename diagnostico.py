"""Diagnóstico do ambiente: verifica Python, dependências, FFmpeg e permissões.

Uso:  python diagnostico.py
"""
from __future__ import annotations

import importlib
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

OK = "[ OK ]"
WARN = "[AVISO]"
FAIL = "[FALHA]"


def _run_version(cmd: list[str]) -> str | None:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    first = (proc.stdout or proc.stderr or "").strip().splitlines()
    return first[0] if first else "ok"


def main() -> int:
    problems = 0
    warnings = 0

    def report(level: str, label: str, detail: str = "") -> None:
        nonlocal problems, warnings
        if level == FAIL:
            problems += 1
        elif level == WARN:
            warnings += 1
        print(f"{level} {label}" + (f" — {detail}" if detail else ""))

    print("=" * 62)
    print(" Media Release Manager — diagnostico de ambiente")
    print("=" * 62)

    # --- Python ---
    version = sys.version_info
    short = (version.major, version.minor)
    report(OK if version >= (3, 10) else FAIL, "Python",
           f"{version.major}.{version.minor}.{version.micro} ({sys.executable})")
    if short < (3, 13):
        report(WARN, "Python 3.13+ recomendado",
               "libtorrent publica wheels para 3.13; o app funciona no fallback interno.")
    elif short > (3, 13):
        report(WARN, "Python > 3.13",
               "o fallback interno de torrents funciona; libtorrent pode nao ter wheel.")
    report(OK if os.name == "nt" else WARN, "Sistema",
           "Windows" if os.name == "nt" else f"{sys.platform} (alvo final e Windows 11)")

    # --- dependências ---
    def check_module(name: str, label: str, required: bool, hint: str = "") -> None:
        try:
            module = importlib.import_module(name)
            ver = getattr(module, "__version__", "") or getattr(module, "version", "")
            report(OK, label, f"versao {ver}" if ver else "instalado")
        except ImportError as exc:
            report(FAIL if required else WARN, label,
                   (f"nao instalado ({exc.__class__.__name__}); {hint}" if hint else "nao instalado"))

    check_module("tkinter", "tkinter (base da interface)", required=True,
                 hint="instale o Python oficial de python.org com Tcl/Tk")
    check_module("customtkinter", "customtkinter (interface)", required=True,
                 hint="pip install customtkinter")
    check_module("PIL", "Pillow (galeria de imagens)", required=False,
                 hint="opcional; sem ele a galeria mostra so os nomes")
    check_module("libtorrent", "libtorrent (torrents)", required=False,
                 hint="opcional; o app usa implementacao interna equivalente ao mktorrent")
    try:
        sqlite3.connect(":memory:").close()
        report(OK, "sqlite3", sqlite3.sqlite_version)
    except Exception as exc:  # noqa: BLE001
        report(FAIL, "sqlite3", str(exc))

    # --- FFmpeg / FFprobe / mktorrent ---
    for tool, args in (("ffmpeg", ["-version"]), ("ffprobe", ["-version"]),
                       ("mktorrent", ["-h"])):
        path = shutil.which(tool)
        if not path:
            if tool == "mktorrent":
                report(WARN, "mktorrent", "opcional (o app gera torrents sozinho)")
            else:
                report(FAIL, tool,
                       "nao encontrado no PATH. Windows: winget install -e --id Gyan.FFmpeg "
                       "(depois feche e reabra o app) ou baixe em "
                       "https://www.gyan.dev/ffmpeg/builds/ e aponte o caminho em Configuracoes")
            continue
        version_line = _run_version([path] + args) or "encontrado"
        report(OK, tool, f"{path} — {version_line[:47]}")

    # --- pastas do app ---
    try:
        from utils.helpers import app_data_dir
        data_dir = app_data_dir()
        probe = data_dir / ".write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        report(OK, "Pasta de dados gravavel", str(data_dir))
    except Exception as exc:  # noqa: BLE001
        report(FAIL, "Pasta de dados", str(exc))

    # --- import do núcleo ---
    try:
        from core import media_probe, naming, remuxer, renamer, scanner, screenshot_generator, torrent_creator  # noqa: F401
        report(OK, "Modulos do nucleo", "importados com sucesso")
    except Exception as exc:  # noqa: BLE001
        report(FAIL, "Modulos do nucleo", str(exc))

    # --- settings.json existente ---
    try:
        from config.settings import Settings
        s = Settings()
        report(OK, "Configuracoes", f"tema={s.get('theme')} | screenshots={s.get('screenshots_dir')} | "
                                    f"torrents={s.get('torrent_output_dir')} | "
                                    f"dual_audio_tracks={s.get('dual_audio_tracks')}")
    except Exception as exc:  # noqa: BLE001
        report(WARN, "Configuracoes", str(exc))

    print("-" * 62)
    if problems:
        print(f"Resultado: {problems} problema(s), {warnings} aviso(s). Corrija os itens [FALHA].")
    elif warnings:
        print(f"Resultado: ambiente OK com {warnings} aviso(s) nao bloqueante(s).")
    else:
        print("Resultado: ambiente 100% pronto.")
    print("=" * 62)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
