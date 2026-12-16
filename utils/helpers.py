"""Funções auxiliares gerais (sem dependências de GUI)."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

APP_TITLE = "Media Release Manager"
APP_NAME = "MediaReleaseManager"
APP_VERSION = "1.0.0"

VIDEO_EXTENSIONS = {
    ".mkv", ".mp4", ".avi", ".mov", ".m4v", ".ts", ".m2ts", ".wmv", ".flv", ".webm", ".mpg", ".mpeg",
}

AUDIO_EXTENSIONS = {".ac3", ".eac3", ".dts", ".aac", ".flac", ".ogg", ".opus", ".mka"}

SUBTITLE_EXTENSIONS = {".srt", ".ass", ".ssa", ".sub", ".idx", ".vtt"}

# Caracteres proibidos no Windows + controle
_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_MULTI_DOT = re.compile(r"\.{2,}")


def is_windows() -> bool:
    return os.name == "nt"


def hidden_process_kwargs() -> dict:
    """Argumentos extras para subprocess que evitam janela de console no Windows.

    Sem isso, cada chamada a ffmpeg/ffprobe (uma por episódio) abre e fecha
    rapidamente uma janela preta — visível ao gerar MediaInfo, analisar
    áudio/vídeo, DUAL, remux e screenshots. Em outros sistemas retorna {}.
    """
    if os.name != "nt":
        return {}
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = subprocess.SW_HIDE
    return {
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
        "startupinfo": startupinfo,
    }


def project_root() -> Path:
    """Raiz do projeto ou pasta temporária do PyInstaller (_MEIPASS)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent


def _app_data_base() -> Path:
    if is_windows():
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))


def app_data_dir() -> Path:
    """Diretório gravável para settings, banco e logs."""
    base = _app_data_base()
    path = base / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir() -> Path:
    path = app_data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_config_path() -> Path:
    return project_root() / "config" / "defaults.json"


def user_settings_path() -> Path:
    return app_data_dir() / "settings.json"


def db_path() -> Path:
    return app_data_dir() / "history.db"


def sanitize_filename(name: str) -> str:
    """Remove caracteres inválidos e normaliza separadores."""
    name = _ILLEGAL.sub("", name).strip()
    name = _MULTI_DOT.sub(".", name)
    name = re.sub(r"\s{2,}", " ", name)
    return name.strip(" .-")


def normalize_title(text: str) -> str:
    """'WEB-DL.AAC2.0' -> 'WEB-DL AAC2.0' (para exibição)."""
    text = re.sub(r"[._]+", " ", text)
    return re.sub(r"\s{2,}", " ", text).strip(" -")


def human_size(num_bytes: int) -> str:
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{num_bytes} B"


def human_duration(seconds: float | None) -> str:
    if not seconds:
        return "—"
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
