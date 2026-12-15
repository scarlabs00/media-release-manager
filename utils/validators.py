"""Validações de entradas do usuário e de caminhos."""
from __future__ import annotations

from pathlib import Path

from utils.helpers import sanitize_filename

ISO_LANGS = {
    "por": "Português", "pob": "Português (BR)", "pb": "Português (BR)",
    "pt": "Português", "pt-br": "Português (BR)", "pt-br": "Português (BR)",
    "eng": "Inglês", "en": "Inglês", "en-us": "Inglês", "en-gb": "Inglês",
    "spa": "Espanhol", "es": "Espanhol", "lat": "Latino",
    "jpn": "Japonês", "ja": "Japonês", "fra": "Francês", "fre": "Francês",
    "deu": "Alemão", "ger": "Alemão", "ita": "Italiano", "rus": "Russo",
    "chi": "Chinês", "zho": "Chinês", "kor": "Coreano", "und": "Indefinido",
}


def normalize_lang(code: str | None) -> str | None:
    """Código ISO -> chave canônica em minúsculas (ou None)."""
    if not code:
        return None
    c = code.strip().lower().replace("_", "-")
    if c in ISO_LANGS:
        return c
    base = c.split("-")[0]
    return base if base in ISO_LANGS else None


def lang_display_name(code: str | None) -> str:
    key = normalize_lang(code)
    return ISO_LANGS.get(key, code or "Desconhecido") if key else (code or "Desconhecido")


def is_portuguese(code: str | None) -> bool:
    key = normalize_lang(code)
    return key in {"por", "pob", "pb", "pt", "pt-br"}


def is_english(code: str | None) -> bool:
    key = normalize_lang(code)
    return key in {"eng", "en", "en-us", "en-gb"}


def validate_filename(name: str) -> tuple[bool, str]:
    cleaned = sanitize_filename(name)
    if not cleaned:
        return False, "Nome vazio ou inválido."
    if cleaned in {".", ".."}:
        return False, "Nome reservado."
    if len(cleaned) > 200:
        return False, "Nome muito longo (máx. 200 caracteres)."
    return True, cleaned


def validate_tracker_url(url: str) -> tuple[bool, str]:
    url = (url or "").strip()
    if not url:
        return False, "Informe a URL do tracker."
    if not (url.startswith("http://") or url.startswith("https://") or url.startswith("udp://")):
        return False, "URL deve começar com http://, https:// ou udp://."
    return True, url


def validate_piece_length(piece_length: int) -> bool:
    """libtorrent aceita 16KiB..64MiB, tipicamente potências de 2."""
    return 16 * 1024 <= piece_length <= 64 * 1024 * 1024 and (piece_length & (piece_length - 1)) == 0


def validate_existing_dir(path: str | Path) -> bool:
    return bool(path) and Path(path).is_dir()
