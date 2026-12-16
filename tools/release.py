"""Automatiza releases: bump de versão, commit, tag e push.

Uso:
    python tools/release.py patch      # 1.0.0 -> 1.0.1
    python tools/release.py minor      # 1.0.0 -> 1.1.0
    python tools/release.py major      # 1.0.0 -> 2.0.0
    python tools/release.py --set 1.2.3
    python tools/release.py --keep     # só cria a tag da versão atual
    python tools/release.py patch --dry-run
    python tools/release.py patch --no-push

O script atualiza APP_VERSION em utils/helpers.py, roda os testes, cria o
commit "Release vX.Y.Z", cria a tag anotada e faz push do branch + tag.
O push da tag dispara o workflow "Build Installer", que gera o Setup .exe e
publica a Release no GitHub automaticamente.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

HELPERS = ROOT / "utils" / "helpers.py"
VERSION_RE = re.compile(r'^(APP_VERSION\s*=\s*")(\d+\.\d+\.\d+)(")', re.MULTILINE)
# Versões de release também podem ter 2 partes (ex.: 1.0); normaliza para 3.
SEMVER_RE = re.compile(r"^\d+\.\d+(?:\.\d+)?$")


class ReleaseError(RuntimeError):
    """Erro amigável do processo de release."""


def parse_version(version: str) -> tuple[int, int, int]:
    """Converte '1.2.3' (ou '1.2') em tupla (major, minor, patch)."""
    raw = version.strip().lstrip("vV")
    if not SEMVER_RE.match(raw):
        raise ReleaseError(f"Versão inválida: {version!r} (use X.Y.Z, ex.: 1.0.0)")
    parts = [int(p) for p in raw.split(".")]
    while len(parts) < 3:
        parts.append(0)
    return parts[0], parts[1], parts[2]


def format_version(parts: tuple[int, int, int]) -> str:
    return f"{parts[0]}.{parts[1]}.{parts[2]}"


def bump_version(current: str, part: str) -> str:
    """Retorna a próxima versão: part = 'major' | 'minor' | 'patch' | 'keep'."""
    major, minor, patch = parse_version(current)
    if part == "major":
        return format_version((major + 1, 0, 0))
    if part == "minor":
        return format_version((major, minor + 1, 0))
    if part == "patch":
        return format_version((major, minor, patch + 1))
    if part == "keep":
        return format_version((major, minor, patch))
    raise ReleaseError(f"Tipo de bump inválido: {part!r}")


def read_version(helpers_text: str | None = None) -> str:
    text = HELPERS.read_text(encoding="utf-8") if helpers_text is None else helpers_text
    match = VERSION_RE.search(text)
    if not match:
        raise ReleaseError("APP_VERSION não encontrado em utils/helpers.py")
    return match.group(2)


def set_version_in_text(text: str, version: str) -> str:
    """Atualiza APP_VERSION no conteúdo de helpers.py preservando o resto."""
    normalized = format_version(parse_version(version))
    updated, count = VERSION_RE.subn(rf"\g<1>{normalized}\g<3>", text, count=1)
    if count == 0:
        raise ReleaseError("APP_VERSION não encontrado em utils/helpers.py")
    return updated


def _run(cmd: list[str], *, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, cwd=str(ROOT), text=True)
    if check and proc.returncode != 0:
        raise ReleaseError(f"Comando falhou ({proc.returncode}): {' '.join(cmd)}")
    return proc


def _git_output(*args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=str(ROOT), text=True,
                          capture_output=True)
    if proc.returncode != 0:
        raise ReleaseError(f"git {' '.join(args)} falhou: {proc.stderr.strip()}")
    return proc.stdout.strip()


def ensure_clean_worktree() -> None:
    if _git_output("status", "--porcelain"):
        raise ReleaseError(
            "Há alterações não commitadas. Faça commit ou use --no-commit antes de liberar."
        )


def tag_exists(tag: str) -> bool:
    proc = subprocess.run(["git", "tag", "--list", tag], cwd=str(ROOT),
                          text=True, capture_output=True)
    return bool(proc.stdout.strip())


def run_tests(python_exe: Path | str) -> None:
    print("  Rodando testes automáticos...")
    proc = subprocess.run(
        [str(python_exe), "-m", "unittest", "discover", "-s", "tests", "-t", "."],
        cwd=str(ROOT),
    )
    if proc.returncode != 0:
        raise ReleaseError("Os testes falharam; release interrompida.")


def release(*, kind: str = "patch", version: str | None = None,
            keep: bool = False, dry_run: bool = False, push: bool = True,
            run_test: bool = True, no_commit: bool = False,
            python_exe: Path | str | None = None) -> str:
    """Executa o fluxo de release e devolve a versão/tag final (ex.: 'v1.0.1')."""
    current = read_version()
    if version is not None:
        target = format_version(parse_version(version))
    elif keep:
        target = bump_version(current, "keep")
    else:
        target = bump_version(current, kind)
    tag = f"v{target}"

    print("=" * 62)
    print(f" Release {tag} (versão atual: {current})")
    print("=" * 62)

    if not dry_run:
        ensure_clean_worktree()
    if tag_exists(tag):
        raise ReleaseError(f"A tag {tag} já existe. Bump a versão antes de liberar.")

    if dry_run:
        print(f"  [dry-run] APP_VERSION: {current} -> {target}")
        print(f"  [dry-run] commit: Release {tag}")
        print(f"  [dry-run] tag: {tag}")
        print(f"  [dry-run] push: {'origin HEAD + tag' if push else 'não (--no-push)'}")
        return tag

    original_text: str | None = None
    if target != current:
        original_text = HELPERS.read_text(encoding="utf-8")
        HELPERS.write_text(set_version_in_text(original_text, target), encoding="utf-8")

    # Roda os testes já com a versão nova; se falhar, restaura o arquivo.
    try:
        if run_test:
            run_tests(python_exe or sys.executable)
    except Exception:
        if original_text is not None:
            HELPERS.write_text(original_text, encoding="utf-8")
        raise

    if target != current:
        if not no_commit:
            _run(["git", "add", str(HELPERS)])
            _run(["git", "commit", "-m", f"Release {tag}"])
            print(f"  Commit criado: Release {tag}")
    elif not no_commit:
        print(f"  Versão já é {target}; nenhum commit de versão necessário.")

    _run(["git", "tag", "-a", tag, "-m", f"Release {tag}"])
    print(f"  Tag criada: {tag}")

    if push:
        _run(["git", "push", "origin", "HEAD"])
        _run(["git", "push", "origin", tag])
        print(f"  Push feito. O workflow 'Build Installer' vai gerar e publicar {tag}.")
    else:
        print(f"  Push ignorado (--no-push). Para publicar: git push origin HEAD && git push origin {tag}")

    return tag


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Automatiza release (bump, commit, tag, push)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("bump", nargs="?", choices=["major", "minor", "patch"],
                       default=None, help="tipo de incremento (padrão: patch)")
    group.add_argument("--set", dest="version", default=None, metavar="X.Y.Z",
                       help="define uma versão específica")
    group.add_argument("--keep", action="store_true",
                       help="usa a versão atual sem incrementar")
    parser.add_argument("--dry-run", action="store_true", help="mostra o que seria feito")
    parser.add_argument("--no-push", action="store_true", help="não faz push")
    parser.add_argument("--skip-tests", action="store_true", help="pula os testes")
    parser.add_argument("--no-commit", action="store_true",
                        help="não cria commit (use com --no-push ou já commitado)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    kind = args.bump or "patch"
    try:
        release(
            kind=kind,
            version=args.version,
            keep=args.keep,
            dry_run=args.dry_run,
            push=not args.no_push,
            run_test=not args.skip_tests,
            no_commit=args.no_commit,
        )
    except ReleaseError as exc:
        print(f"\nERRO: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
