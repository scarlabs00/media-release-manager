"""Gera o instalador profissional do Media Release Manager (Setup .exe).

Fluxo (não usa nenhum .bat):
  1. Roda os testes automáticos (opcional: --skip-tests)
  2. Gera o ícone e o executável com PyInstaller (MediaReleaseManager.spec)
  3. Baixa/extrai FFmpeg e FFprobe para build/ffmpeg/bin
  4. Baixa/extrai o MediaInfo CLI para build/mediainfo/bin
  5. Compila installer/MediaReleaseManager.iss com o Inno Setup (ISCC)

Uso no Windows (ou CI):
    python tools\\build_installer.py
    python tools\\build_installer.py --ffmpeg-zip C:\\cache\\ffmpeg.zip
    python tools\\build_installer.py --skip-pyinstaller --skip-tests

Sem o Inno Setup, use --prepare-only para deixar dist/ e build/ffmpeg prontos.
O instalador final fica em dist/installer/MediaReleaseManager-Setup-<versão>.exe.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = Path(__file__).resolve().parent
for _path in (str(ROOT), str(TOOLS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import instalar as legacy_installer  # noqa: E402
from utils.helpers import APP_NAME, APP_TITLE, APP_VERSION  # noqa: E402

SPEC = ROOT / "MediaReleaseManager.spec"
ISS_PATH = ROOT / "installer" / "MediaReleaseManager.iss"
DIST_APP = ROOT / "dist" / "MediaReleaseManager"
DIST_INSTALLER = ROOT / "dist" / "installer"
FFMPEG_STAGE = ROOT / "build" / "ffmpeg" / "bin"
FFMPEG_CACHE = ROOT / "build" / "cache" / "ffmpeg-release-essentials.zip"
MEDIAINFO_STAGE = ROOT / "build" / "mediainfo" / "bin"
MEDIAINFO_CACHE = ROOT / "build" / "cache" / "mediainfo-cli.zip"
EXE_NAME = "MediaReleaseManager.exe"
SETUP_BASENAME = f"{APP_NAME}-Setup"
FFMPEG_TOOLS = ("ffmpeg.exe", "ffprobe.exe")
MEDIAINFO_TOOLS = (legacy_installer.MEDIAINFO_EXE,)


class BuildError(RuntimeError):
    """Erro com mensagem amigável para quem está gerando o instalador."""


def info(message: str) -> None:
    print(f"  {message}")


def step(number: int, total: int, title: str) -> None:
    print(f"\n[{number}/{total}] {title}")


def app_version() -> str:
    """Versão do app (usada no nome do instalador e nos metadados)."""
    return APP_VERSION


def run_tests(python_exe: Path | str) -> None:
    info("Rodando testes automáticos...")
    proc = subprocess.run(
        [str(python_exe), "-m", "unittest", "discover", "-s", "tests", "-t", "."],
        cwd=str(ROOT),
    )
    if proc.returncode != 0:
        raise BuildError("Os testes automáticos falharam; build do instalador interrompido.")


def build_pyinstaller(python_exe: Path | str) -> Path:
    """Gera o ícone (se preciso) e o executável one-dir com PyInstaller."""
    info("Gerando ícone...")
    proc = subprocess.run([str(python_exe), "tools/gerar_icone.py"], cwd=str(ROOT))
    if proc.returncode != 0:
        raise BuildError("Falha ao gerar o ícone do aplicativo.")

    info("Empacotando com PyInstaller (pode levar alguns minutos)...")
    proc = subprocess.run(
        [str(python_exe), "-m", "PyInstaller", "--clean", "--noconfirm", str(SPEC)],
        cwd=str(ROOT),
    )
    exe = DIST_APP / EXE_NAME
    if proc.returncode != 0 or not (DIST_APP / EXE_NAME).is_file():
        # Em builds não-Windows o executável não tem extensão .exe; valida a pasta.
        if proc.returncode != 0 or not DIST_APP.is_dir():
            raise BuildError("Falha no PyInstaller. Leia as mensagens acima.")
    return exe


def stage_ffmpeg(dest_bin: Path | None = None, *, archive: Path | None = None,
                 url: str | None = None, cache: Path | None = None) -> Path:
    """Baixa (ou usa zip local) e extrai ffmpeg.exe/ffprobe.exe para `dest_bin`."""
    dest = Path(dest_bin or FFMPEG_STAGE)
    if archive is None:
        cache_path = Path(cache or FFMPEG_CACHE)
        source_url = url or legacy_installer.FFMPEG_URL
        if cache_path.is_file():
            info(f"Usando cache do FFmpeg: {cache_path}")
            archive = cache_path
        else:
            info(f"Baixando FFmpeg de {source_url} ...")
            archive = legacy_installer.download_file(source_url, cache_path)
    info(f"Extraindo FFmpeg/FFprobe para {dest} ...")
    legacy_installer.extract_ffmpeg_zip(Path(archive), dest)
    for tool in FFMPEG_TOOLS:
        if not (dest / tool).is_file():
            raise BuildError(f"FFmpeg incompleto: {dest / tool} não encontrado.")
    return dest


def stage_mediainfo(dest_bin: Path | None = None, *, archive: Path | None = None,
                    url: str | None = None, cache: Path | None = None) -> Path:
    """Baixa (ou usa zip local) e extrai o MediaInfo CLI para `dest_bin`."""
    dest = Path(dest_bin or MEDIAINFO_STAGE)
    if archive is None:
        cache_path = Path(cache or MEDIAINFO_CACHE)
        source_url = url or legacy_installer.MEDIAINFO_URL
        if cache_path.is_file():
            info(f"Usando cache do MediaInfo CLI: {cache_path}")
            archive = cache_path
        else:
            info(f"Baixando MediaInfo CLI de {source_url} ...")
            archive = legacy_installer.download_file(source_url, cache_path)
    info(f"Extraindo MediaInfo CLI para {dest} ...")
    legacy_installer.extract_mediainfo_zip(Path(archive), dest)
    for tool in MEDIAINFO_TOOLS:
        if not (dest / tool).is_file():
            raise BuildError(f"MediaInfo incompleto: {dest / tool} não encontrado.")
    return dest


def _iscc_search_paths() -> list[Path]:
    candidates: list[Path] = []
    for env_name in ("ISCC_PATH", "ISCC"):
        value = os.environ.get(env_name, "").strip()
        if value:
            candidates.append(Path(value))
    found = shutil.which("iscc") or shutil.which("ISCC")
    if found:
        candidates.append(Path(found))
    if os.name == "nt":
        bases = [
            os.environ.get("LOCALAPPDATA", ""),
            os.environ.get("ProgramFiles(x86)", ""),
            os.environ.get("ProgramFiles", ""),
        ]
        for base in bases:
            if base:
                candidates.append(Path(base) / "Programs" / "Inno Setup 6" / "ISCC.exe")
                candidates.append(Path(base) / "Inno Setup 6" / "ISCC.exe")
    return candidates


def find_iscc(explicit: Path | str | None = None) -> Path | None:
    """Localiza o compilador ISCC.exe do Inno Setup 6."""
    if explicit:
        path = Path(explicit)
        return path if path.is_file() else None
    for candidate in _iscc_search_paths():
        if candidate.is_file():
            return candidate
    return None


def _iss_relative(path: Path, base: Path | None = None) -> str:
    """Caminho relativo à pasta do .iss (o Inno resolve Source relativo ao script).

    Em caminhos de unidades diferentes (Windows), relpath lança ValueError;
    nesse caso devolve o caminho absoluto (o Inno Setup aceita).
    """
    start = Path(base) if base is not None else ISS_PATH.parent
    try:
        rel = os.path.relpath(str(path), str(start))
    except ValueError:
        rel = str(path)
    return rel.replace("/", "\\")


def iscc_command(iscc: Path | str, *, version: str,
                 source_dir: Path = DIST_APP,
                 ffmpeg_dir: Path = FFMPEG_STAGE,
                 mediainfo_dir: Path = MEDIAINFO_STAGE,
                 output_dir: Path = DIST_INSTALLER,
                 iss: Path = ISS_PATH) -> list[str]:
    """Monta a linha de comando do ISCC com as definições do build."""
    base = Path(iss).parent
    return [
        str(iscc),
        f"/DMyAppVersion={version}",
        f"/DSourceDir={_iss_relative(source_dir, base)}",
        f"/DFfmpegDir={_iss_relative(ffmpeg_dir, base)}",
        f"/DMediainfoDir={_iss_relative(mediainfo_dir, base)}",
        f"/DOutputDir={_iss_relative(output_dir, base)}",
        str(iss),
    ]


def compile_installer(*, iscc: Path | str, version: str,
                      source_dir: Path = DIST_APP,
                      ffmpeg_dir: Path = FFMPEG_STAGE,
                      mediainfo_dir: Path = MEDIAINFO_STAGE,
                      output_dir: Path = DIST_INSTALLER,
                      iss: Path = ISS_PATH) -> Path:
    """Executa o ISCC e devolve o caminho do Setup .exe gerado."""
    output_dir.mkdir(parents=True, exist_ok=True)
    cmd = iscc_command(iscc, version=version, source_dir=source_dir,
                       ffmpeg_dir=ffmpeg_dir, mediainfo_dir=mediainfo_dir,
                       output_dir=output_dir, iss=iss)
    info("Compilando instalador com Inno Setup...")
    proc = subprocess.run(cmd, cwd=str(ROOT))
    setup = output_dir / f"{SETUP_BASENAME}-{version}.exe"
    if proc.returncode != 0 or not setup.is_file():
        raise BuildError("Falha ao compilar o instalador com o Inno Setup (ISCC).")
    return setup


def build_installer(*, version: str | None = None, skip_tests: bool = False,
                    skip_pyinstaller: bool = False, skip_ffmpeg: bool = False,
                    skip_mediainfo: bool = False,
                    ffmpeg_zip: Path | None = None,
                    mediainfo_zip: Path | None = None,
                    iscc: Path | str | None = None,
                    python_exe: Path | str | None = None,
                    prepare_only: bool = False) -> Path | None:
    """Executa o pipeline completo de build do instalador."""
    version = version or app_version()
    py = Path(python_exe or sys.executable)
    total = 5
    print("=" * 62)
    print(f" {APP_TITLE} {version} — build do instalador")
    print("=" * 62)

    step(1, total, "Executando testes automáticos")
    if skip_tests:
        info("Testes ignorados (--skip-tests).")
    else:
        run_tests(py)

    step(2, total, "Gerando executável com PyInstaller")
    if skip_pyinstaller:
        if not DIST_APP.is_dir():
            raise BuildError(f"{DIST_APP} não existe; rode sem --skip-pyinstaller.")
        info(f"Reutilizando build existente em {DIST_APP}.")
    else:
        build_pyinstaller(py)

    step(3, total, "Preparando FFmpeg/FFprobe embutidos")
    if skip_ffmpeg:
        missing = [t for t in FFMPEG_TOOLS if not (FFMPEG_STAGE / t).is_file()]
        if missing:
            raise BuildError(
                f"FFmpeg não preparado em {FFMPEG_STAGE}: falta {', '.join(missing)}."
            )
        info(f"Reutilizando FFmpeg de {FFMPEG_STAGE}.")
    else:
        stage_ffmpeg(FFMPEG_STAGE, archive=ffmpeg_zip)

    step(4, total, "Preparando MediaInfo CLI embutido")
    if skip_mediainfo:
        missing = [t for t in MEDIAINFO_TOOLS if not (MEDIAINFO_STAGE / t).is_file()]
        if missing:
            raise BuildError(
                f"MediaInfo CLI não preparado em {MEDIAINFO_STAGE}: falta {', '.join(missing)}."
            )
        info(f"Reutilizando MediaInfo CLI de {MEDIAINFO_STAGE}.")
    else:
        stage_mediainfo(MEDIAINFO_STAGE, archive=mediainfo_zip)

    step(5, total, "Compilando instalador (Inno Setup)")
    if prepare_only:
        info("--prepare-only: instalador não será compilado.")
        return None
    resolved_iscc = find_iscc(iscc)
    if resolved_iscc is None:
        raise BuildError(
            "Inno Setup (ISCC.exe) não encontrado.\n"
            "  Instale o Inno Setup 6 (https://jrsoftware.org/isinfo.php) ou use o\n"
            "  workflow .github/workflows/build-installer.yml no GitHub Actions.\n"
            "  Também é possível passar o caminho com --iscc \"C:\\Program Files (x86)\\Inno Setup 6\\ISCC.exe\"."
        )
    setup = compile_installer(iscc=resolved_iscc, version=version,
                              source_dir=DIST_APP, ffmpeg_dir=FFMPEG_STAGE,
                              mediainfo_dir=MEDIAINFO_STAGE)
    print("\n" + "=" * 62)
    print(f" Instalador gerado com sucesso: {setup}")
    print("=" * 62)
    return setup


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build do instalador profissional")
    parser.add_argument("--version", default=None, help="versão exibida no instalador")
    parser.add_argument("--skip-tests", action="store_true", help="pula os testes automáticos")
    parser.add_argument("--skip-pyinstaller", action="store_true",
                        help="reutiliza dist/MediaReleaseManager já gerado")
    parser.add_argument("--skip-ffmpeg", action="store_true",
                        help="reutiliza build/ffmpeg/bin já preparado")
    parser.add_argument("--ffmpeg-zip", type=Path, default=None,
                        help="usa um ffmpeg-release-essentials.zip local")
    parser.add_argument("--skip-mediainfo", action="store_true",
                        help="reutiliza build/mediainfo/bin já preparado")
    parser.add_argument("--mediainfo-zip", type=Path, default=None,
                        help="usa um MediaInfo_CLI_*_Windows_x64.zip local")
    parser.add_argument("--iscc", default=None, help="caminho do ISCC.exe do Inno Setup")
    parser.add_argument("--prepare-only", action="store_true",
                        help="prepara dist/ e FFmpeg sem compilar o instalador")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        build_installer(
            version=args.version,
            skip_tests=args.skip_tests,
            skip_pyinstaller=args.skip_pyinstaller,
            skip_ffmpeg=args.skip_ffmpeg,
            ffmpeg_zip=args.ffmpeg_zip,
            iscc=args.iscc,
            prepare_only=args.prepare_only,
        )
    except (BuildError, legacy_installer.InstallerError) as exc:
        print(f"\nERRO: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
