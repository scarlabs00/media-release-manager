"""Criação de torrents privados, equivalente ao mktorrent:

    mktorrent -p -l 22 -a "https://tracker.example/announce.php" \
        -o "Torrents/<nome>.torrent" "<pasta>"

- `-p`  -> private = 1 no info dict
- `-l 22` -> piece length = 2^22 = 4 MiB
- `-a`  -> announce URL (completa; pode incluir passkey no próprio URL)
- usa libtorrent quando disponível; senão usa implementação interna (bencode +
  SHA1), validada contra o próprio mktorrent em testes.
"""
from __future__ import annotations

import hashlib
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from core import bencode
from utils.helpers import APP_TITLE, APP_VERSION, VIDEO_EXTENSIONS, sanitize_filename
from utils.logger import get_logger, redact
from utils.validators import validate_piece_length, validate_tracker_url

log = get_logger("torrent")

DEFAULT_PIECE_LENGTH = 1 << 22  # 4 MiB (-l 22)
DEFAULT_OUTPUT_DIRNAME = "Torrents"
CREATOR = f"{APP_TITLE} {APP_VERSION}"

# Pastas e extensões auxiliares que NÃO entram no torrent por padrão
EXCLUDED_DIRS = {"torrents", "screenshots", ".git", "__pycache__"}
EXCLUDED_SUFFIXES = {".torrent", ".db", ".log", ".tmp", ".part", ".partial", ".partial.mkv"}
EXCLUDED_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}


@dataclass
class TorrentResult:
    torrent_path: Path
    name: str
    announce: str
    private: bool
    piece_length: int
    total_size: int = 0
    file_count: int = 0
    info_hash: str = ""
    piece_count: int = 0
    backend: str = ""
    status: str = "ok"  # ok | error
    message: str = ""
    warnings: list[str] = field(default_factory=list)
    created_at: str = ""


# ------------------------------------------------------------- announce
def mask_announce(url: str) -> str:
    """Exibe announce sem revelar passkey."""
    return redact(re.sub(r"(?i)((?:passkey|key|authkey)=)[^&\s]+", r"\1***", url or ""))


def build_mktorrent_command(
    *,
    name: str,
    announce: str,
    output: str | Path,
    piece_length: int = DEFAULT_PIECE_LENGTH,
    private: bool = True,
    parent_dir: str | Path | None = None,
    comment: str = "",
) -> str:
    """Equivalente legível em mktorrent (para conferência/exibição)."""
    exp = int(round(piece_length.bit_length() - 1)) if piece_length > 0 else 22
    args: list[str] = []
    if private:
        args.append("-p")
    args += ["-l", str(exp)]
    if announce:
        args += ["-a", f'"{mask_announce(announce)}"']
    if comment:
        args += ["-c", f'"{comment}"']
    args += ["-o", f'"{output}"', f'"{name}"']
    cmd = "mktorrent \\\n  " + " \\\n  ".join(args)
    if parent_dir:
        cmd = f'cd "{parent_dir}"\nmkdir -p "{Path(output).parent}"\n{cmd}'
    return cmd


# ------------------------------------------------------------ validação
def collect_files(target: Path, *, include_aux: bool = False) -> list[Path]:
    """Lista arquivos do torrent.

    - Filme (arquivo): o próprio arquivo, sem pasta.
    - Pasta da temporada: por padrão somente os episódios (arquivos de vídeo);
      `include_aux=True` inclui também auxiliares (compatibilidade/testes).
    """
    if target.is_file():
        return [target]
    if not target.is_dir():
        raise FileNotFoundError(f"Alvo não encontrado: {target}")

    files: list[Path] = []
    for root, dirs, names in os.walk(target):
        if not include_aux:
            dirs[:] = [d for d in dirs if d.lower() not in EXCLUDED_DIRS]
        dirs.sort()
        for name in sorted(names):
            if not include_aux:
                if name in EXCLUDED_NAMES or name.startswith("."):
                    continue
                if _is_aux_file(name):
                    continue
                # na pasta da temporada entram somente os episódios (vídeos)
                if Path(name).suffix.lower() not in VIDEO_EXTENSIONS:
                    continue
            files.append(Path(root) / name)
    files.sort(key=lambda p: p.relative_to(target).as_posix().encode("utf-8")
               if target.is_dir() else p.name.encode("utf-8"))
    return files


def _is_aux_file(name: str) -> bool:
    lower = name.lower()
    if lower.endswith(".partial.mkv") or lower.endswith(".part.jpg"):
        return True
    return Path(lower).suffix in EXCLUDED_SUFFIXES


def validate_target(target: str | Path, *, include_aux: bool = False) -> list[str]:
    """Valida o alvo antes de criar o torrent. Retorna lista de problemas."""
    target = Path(target)
    problems: list[str] = []
    if not target.exists():
        return [f"Pasta/arquivo não encontrado: {target}"]
    try:
        files = collect_files(target, include_aux=include_aux)
    except OSError as exc:
        return [f"Não foi possível ler o alvo: {exc}"]
    if not files:
        problems.append("Nenhum arquivo para incluir no torrent "
                        "(arquivos auxiliares são ignorados por padrão).")
    for f in files:
        if f.is_symlink() and not f.exists():
            problems.append(f"Link simbólico quebrado: {f.name}")
        elif not os.access(f, os.R_OK):
            problems.append(f"Sem permissão de leitura: {f.name}")
    if problems:
        return problems
    if target.is_dir():
        total = sum(f.stat().st_size for f in files)
        if total == 0:
            problems.append("Todos os arquivos do alvo têm 0 bytes.")
    return problems


def target_warnings(target: str | Path, *, include_aux: bool = False) -> list[str]:
    """Avisos não bloqueantes (ex.: pasta suspeitamente pequena)."""
    target = Path(target)
    if not target.is_dir():
        return []
    files = collect_files(target, include_aux=include_aux)
    total = sum(f.stat().st_size for f in files)
    warnings: list[str] = []
    if 0 < total < 1024 * 1024:
        warnings.append("Alvo muito pequeno (< 1 MiB); verifique se a pasta é a correta.")
    return warnings


# ----------------------------------------------------------- construção
def _hash_pieces(files: Sequence[Path], piece_length: int) -> tuple[bytes, int]:
    """SHA1 de cada peça, concatenados. Retorna (pieces, total_size)."""
    pieces: list[bytes] = []
    buffer = bytearray()
    total = 0
    for path in files:
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(piece_length - len(buffer))
                if not chunk:
                    break
                buffer.extend(chunk)
                total += len(chunk)
                if len(buffer) == piece_length:
                    pieces.append(hashlib.sha1(bytes(buffer)).digest())
                    buffer.clear()
    if buffer:
        pieces.append(hashlib.sha1(bytes(buffer)).digest())
    return b"".join(pieces), total


def _build_info_dict(target: Path, files: Sequence[Path], name: str,
                     piece_length: int, pieces: bytes, private: bool) -> dict[str, Any]:
    info: dict[str, Any] = {
        "name": name,
        "piece length": piece_length,
        "pieces": pieces,
    }
    if private:
        info["private"] = 1
    if len(files) == 1 and target.is_file():
        info["length"] = files[0].stat().st_size
    else:
        entries = []
        for f in files:
            rel = f.relative_to(target).parts
            entries.append({"length": f.stat().st_size, "path": list(rel)})
        info["files"] = entries
    return info


def _libtorrent_create(target: Path, announce: str, private: bool,
                       piece_length: int, comment: str, include_aux: bool,
                       creation_date: int | None = None) -> dict[str, Any] | None:
    """Cria via libtorrent quando instalado; retorna dados brutos ou None.

    Compatível com libtorrent 2.0 (file_storage/add_files) e 2.1+
    (create_file_entry/create_torrent(lista) + flags.v1_only), sempre gerando
    torrent v1 idêntico ao mktorrent e respeitando os arquivos filtrados por
    `collect_files` (auxiliares fora por padrão). O nome raiz vem do basename
    do alvo (mesmo comportamento do mktorrent).
    """
    try:
        import libtorrent as lt  # type: ignore
    except ImportError:
        return None

    files = collect_files(target, include_aux=include_aux)
    if not files:
        return None

    parent = target.parent
    try:
        file_entry_cls = getattr(lt, "create_file_entry", None)
        if file_entry_cls is not None:
            # libtorrent >= 2.1
            entries = [
                file_entry_cls(f.relative_to(parent).as_posix(), f.stat().st_size)
                for f in files
            ]
            flags = getattr(getattr(lt, "create_torrent", None), "v1_only", 0)
            ct = lt.create_torrent(entries, piece_length, flags)
        else:
            # libtorrent 2.0.x: file_storage + add_files (com filtro dos auxiliares)
            allowed = {os.path.normcase(str(f.resolve())) for f in files}
            fs = lt.file_storage()
            lt.add_files(
                fs, str(target),
                lambda p: os.path.normcase(str(Path(p).resolve())) in allowed,
            )
            ct = lt.create_torrent(fs, piece_size=piece_length)
        lt.set_piece_hashes(ct, str(parent))
        ct.set_priv(bool(private))
        if announce:
            ct.add_tracker(announce)
        if comment:
            ct.set_comment(comment)
        ct.set_creator(CREATOR)
        if creation_date is not None:
            ct.set_creation_date(int(creation_date))
        entry = ct.generate()
        raw = lt.bencode(entry)
        info = entry.get(b"info") if isinstance(entry, dict) else None
        if info is None:
            info = entry["info"]
        info_hash = hashlib.sha1(lt.bencode(info)).hexdigest()
        # Garante que o .torrent gerado é v1 válido antes de aceitá-lo.
        decoded = bencode.decode(raw)
        if not isinstance(decoded, dict) or b"info" not in decoded:
            raise ValueError("torrent gerado sem dicionário 'info'")
    except Exception as exc:  # noqa: BLE001 - qualquer falha cai no backend interno
        log.warning("libtorrent falhou; usando backend interno: %s", exc)
        return None
    return {
        "raw": raw,
        "info_hash": info_hash,
        "file_count": len(files),
        "total_size": sum(f.stat().st_size for f in files),
    }


def create_torrent(
    target: str | Path,
    *,
    announce: str,
    name: str | None = None,
    output: str | Path | None = None,
    output_dir: str | Path | None = None,
    parent_dir: str | Path | None = None,
    private: bool = True,
    piece_length: int = DEFAULT_PIECE_LENGTH,
    comment: str = "",
    include_aux: bool = False,
    overwrite: bool = False,
    creation_date: int | None = None,
    backend: str = "auto",
) -> TorrentResult:
    """Cria o arquivo .torrent (privado por padrão).

    Estrutura igual ao mktorrent: o alvo é a pasta da temporada, o nome do
    torrent é o nome dessa pasta e a saída padrão é <pai>/Torrents/<nome>.torrent.
    """
    target = Path(target)
    ok, msg = validate_tracker_url(announce)
    if not ok:
        return TorrentResult(Path(output or ""), name or target.name, "", private, piece_length,
                             status="error", message=msg)
    if not validate_piece_length(piece_length):
        return TorrentResult(Path(output or ""), name or target.name, mask_announce(announce),
                             private, piece_length, status="error",
                             message="Piece length deve ser potência de 2 entre 16 KiB e 64 MiB.")

    torrent_name = sanitize_filename(name or target.name)
    if not torrent_name:
        return TorrentResult(Path(output or ""), "", mask_announce(announce), private,
                             piece_length, status="error", message="Nome do torrent inválido.")

    problems = validate_target(target, include_aux=include_aux)
    if problems:
        return TorrentResult(Path(output or ""), torrent_name, mask_announce(announce),
                             private, piece_length, status="error",
                             message="; ".join(problems[:3]))

    base_dir = Path(parent_dir) if parent_dir else target.parent
    if output is None:
        out_dir = Path(output_dir) if output_dir else base_dir / DEFAULT_OUTPUT_DIRNAME
        output_path = out_dir / f"{torrent_name}.torrent"
    else:
        output_path = Path(output)
    if output_path.exists() and not overwrite:
        return TorrentResult(output_path, torrent_name, mask_announce(announce), private,
                             piece_length, status="error",
                             message="Arquivo .torrent já existe (não será sobrescrito).")

    files = collect_files(target, include_aux=include_aux)
    warnings = target_warnings(target, include_aux=include_aux)
    used_backend = "builtin"
    raw: bytes | None = None
    info_hash = ""
    total_size = sum(f.stat().st_size for f in files)

    if backend in ("auto", "libtorrent") and torrent_name == target.name:
        lt_data = _libtorrent_create(target, announce, private,
                                     piece_length, comment, include_aux,
                                     creation_date=creation_date)
        if lt_data is not None:
            raw = lt_data["raw"]
            info_hash = lt_data["info_hash"]
            used_backend = "libtorrent"

    if raw is None:
        pieces, total_size = _hash_pieces(files, piece_length)
        info = _build_info_dict(target, files, torrent_name, piece_length, pieces, private)
        info_hash = hashlib.sha1(bencode.encode(info)).hexdigest()
        date = int(creation_date if creation_date is not None else time.time())
        torrent: dict[str, Any] = {
            "announce": announce,
            "created by": CREATOR,
            "creation date": date,
            "info": info,
        }
        if comment:
            torrent["comment"] = comment
        raw = bencode.encode(torrent)

    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = output_path.with_name(output_path.name + ".tmp")
        tmp.write_bytes(raw)
        os.replace(tmp, output_path)
    except OSError as exc:
        return TorrentResult(output_path, torrent_name, mask_announce(announce), private,
                             piece_length, status="error", message=f"Falha ao salvar: {exc}")

    piece_count = (total_size + piece_length - 1) // piece_length if total_size else 0
    log.info("Torrent criado: %s (%d arquivos, %d bytes, info_hash=%s, backend=%s)",
             output_path.name, len(files), total_size, info_hash, used_backend)
    return TorrentResult(
        torrent_path=output_path, name=torrent_name, announce=mask_announce(announce),
        private=private, piece_length=piece_length, total_size=total_size,
        file_count=len(files), info_hash=info_hash, piece_count=piece_count,
        backend=used_backend, status="ok", warnings=warnings,
    )


# ------------------------------------------------------------ conferência
def read_torrent(path: str | Path) -> dict[str, Any]:
    """Lê um .torrent e devolve metadados legíveis + info_hash."""
    path = Path(path)
    data = path.read_bytes()
    raw = bencode.decode(data)
    if not isinstance(raw, dict) or b"info" not in raw:
        raise ValueError("Arquivo não parece ser um torrent válido (sem 'info').")
    info = raw[b"info"]
    pieces = info.get(b"pieces", b"")
    files = info.get(b"files")
    total = 0
    if files:
        total = sum(int(f.get(b"length", 0)) for f in files)
    else:
        total = int(info.get(b"length", 0))
    announce = raw.get(b"announce", b"")
    announce_list = raw.get(b"announce-list")
    return {
        "path": str(path),
        "name": info.get(b"name", b"").decode("utf-8", errors="replace"),
        "announce": mask_announce(announce.decode("utf-8", errors="replace")),
        "announce_list": [[u.decode("utf-8", errors="replace") for u in tier]
                          for tier in (announce_list or [])],
        "private": int(info.get(b"private", 0) or 0) == 1,
        "piece_length": int(info.get(b"piece length", 0)),
        "piece_count": len(pieces) // 20,
        "expected_piece_count": (total + int(info.get(b"piece length", 1)) - 1)
                                // int(info.get(b"piece length", 1)) if total else 0,
        "pieces_valid": len(pieces) % 20 == 0,
        "total_size": total,
        "file_count": len(files) if files else 1,
        "files": [
            {"path": "/".join(p.decode("utf-8", errors="replace") for p in f[b"path"]),
             "length": int(f[b"length"])}
            for f in (files or [])
        ],
        "info_hash": hashlib.sha1(bencode.encode(info)).hexdigest(),
        "comment": raw.get(b"comment", b"").decode("utf-8", errors="replace"),
        "created_by": raw.get(b"created by", b"").decode("utf-8", errors="replace"),
        "creation_date": int(raw.get(b"creation date", 0) or 0),
    }


def verify_torrent(path: str | Path) -> tuple[bool, list[str], dict[str, Any]]:
    """Verifica integridade/consistência do .torrent gerado."""
    problems: list[str] = []
    meta = read_torrent(path)
    if not meta["name"]:
        problems.append("Info dict sem nome.")
    if not meta["pieces_valid"]:
        problems.append("Campo 'pieces' com tamanho inválido (não múltiplo de 20).")
    if meta["piece_count"] != meta["expected_piece_count"]:
        problems.append(f"Quantidade de peças inconsistente "
                        f"({meta['piece_count']} != {meta['expected_piece_count']}).")
    if meta["piece_length"] <= 0 or (meta["piece_length"] & (meta["piece_length"] - 1)) != 0:
        problems.append("Piece length inválido.")
    if not meta["announce"]:
        problems.append("Torrent sem announce URL.")
    if meta["total_size"] > 0 and meta["file_count"] == 0:
        problems.append("Lista de arquivos vazia.")
    return (not problems), problems, meta
