"""Instalador e verificador de ambiente do Media Release Manager (Windows).

Normalmente é chamado por `instalar.bat`, que antes garante que exista Python.
Também pode ser executado manualmente:

    python tools/instalar.py            # instala/atualiza tudo e gera o .exe
    python tools/instalar.py --check    # apenas verifica o que está faltando
    python tools/instalar.py --skip-build --no-shortcuts

Etapas:
  1. Python (>= 3.10; 3.13 recomendado) e tkinter
  2. FFmpeg/FFprobe (PATH, instalação local ou download do build essentials)
  3. MediaInfo CLI (PATH, instalação local ou download oficial; opcional)
  4. Ambiente virtual `.venv` + dependências (requirements.txt)
  5. Diagnóstico do ambiente
  6. Testes automáticos
  7. Executável com PyInstaller (dist/MediaReleaseManager/MediaReleaseManager.exe)
  8. Atalhos na Área de Trabalho e no Menu Iniciar
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from utils.helpers import APP_TITLE, app_data_dir  # noqa: E402

MIN_PYTHON = (3, 10)
RECOMMENDED_PYTHON = (3, 13)
FFMPEG_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
FFMPEG_TOOLS = ("ffmpeg", "ffprobe")
# MediaInfo CLI (Windows x64): usado para gerar o relatório idêntico ao programa.
MEDIAINFO_VERSION = "26.01"
MEDIAINFO_URL = (
    f"https://mediaarea.net/download/binary/mediainfo/{MEDIAINFO_VERSION}/"
    f"MediaInfo_CLI_{MEDIAINFO_VERSION}_Windows_x64.zip"
)
MEDIAINFO_EXE = "MediaInfo.exe"
MEDIAINFO_FILES = ("MediaInfo.exe", "LIBCURL.DLL")
MEDIAINFO_LICENSE_FILES = ("LICENSE", "License.html")
EXE_RELATIVE = Path("dist") / "MediaReleaseManager" / "MediaReleaseManager.exe"


class InstallerError(RuntimeError):
    """Erro com mensagem amigável para o usuário do instalador."""


def _exe_name(tool: str) -> str:
    return f"{tool}.exe" if os.name == "nt" else tool


def step(number: int, total: int, title: str) -> None:
    print(f"\n[{number}/{total}] {title}")


def info(message: str) -> None:
    print(f"  {message}")


# ------------------------------------------------------------------ Python
def check_python(version_info: tuple[int, ...] | None = None) -> tuple[bool, str]:
    """Valida a versão do Python em execução. Retorna (ok, mensagem)."""
    vi = version_info or sys.version_info
    current = (vi[0], vi[1])
    label = f"{vi[0]}.{vi[1]}.{vi[2] if len(vi) > 2 else 0}"
    if current < MIN_PYTHON:
        return False, (
            f"Python {label} é antigo demais (mínimo {MIN_PYTHON[0]}.{MIN_PYTHON[1]}). "
            "Rode instalar.bat novamente para instalar o Python 3.13."
        )
    if current != RECOMMENDED_PYTHON:
        return True, (
            f"Python {label} encontrado (recomendado 3.13; o app funciona nesta versão)."
        )
    return True, f"Python {label} encontrado (versão recomendada)."


def has_tkinter(python_exe: str | Path) -> bool:
    """Confere se o interpretador informado consegue importar tkinter."""
    try:
        proc = subprocess.run(
            [str(python_exe), "-c", "import tkinter"],
            capture_output=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def find_ffmpeg(app_data: Path | None = None) -> dict[str, Path | None]:
    """Localiza ffmpeg/ffprobe no PATH ou na instalação local do app."""
    data = app_data or app_data_dir()
    local_bin = data / "ffmpeg" / "bin"
    found: dict[str, Path | None] = {}
    for tool in FFMPEG_TOOLS:
        path = shutil.which(tool)
        if path:
            found[tool] = Path(path)
            continue
        candidate = local_bin / _exe_name(tool)
        found[tool] = candidate if candidate.is_file() else None
    return found


def download_file(url: str, dest: Path, *, opener=urllib.request.urlopen,
                  chunk_size: int = 1 << 20) -> Path:
    """Baixa `url` para `dest` via arquivo .part (troca atômica ao final)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_suffix(dest.suffix + ".part")
    with opener(url, timeout=120) as response, open(partial, "wb") as fh:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = response.read(chunk_size)
            if not chunk:
                break
            fh.write(chunk)
            done += len(chunk)
            if total:
                print(f"\r  baixando... {done * 100 // total}% "
                      f"({done // (1 << 20)}/{total // (1 << 20)} MiB)", end="", flush=True)
    if total:
        print()
    partial.replace(dest)
    return dest


def extract_ffmpeg_zip(archive: Path, target_bin: Path) -> Path:
    """Extrai ffmpeg/ffprobe de um zip (layout com .../bin/) para `target_bin`."""
    wanted = {"ffmpeg", "ffprobe", "ffplay"}
    extracted: list[str] = []
    with zipfile.ZipFile(archive) as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            name = Path(member.filename).name
            stem = Path(name).stem.lower()
            suffix = Path(name).suffix.lower()
            if stem not in wanted or suffix not in (".exe", ""):
                continue
            if "bin" not in Path(member.filename).parts:
                continue
            target_bin.mkdir(parents=True, exist_ok=True)
            dest = target_bin / name
            with zf.open(member) as src, open(dest, "wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted.append(name)
    if not any(Path(n).stem.lower() == "ffmpeg" for n in extracted) or \
       not any(Path(n).stem.lower() == "ffprobe" for n in extracted):
        raise InstallerError("O zip baixado não contém ffmpeg/ffprobe em bin/.")
    return target_bin


def install_ffmpeg(app_data: Path | None = None, *, url: str = FFMPEG_URL,
                   archive: Path | None = None) -> Path:
    """Baixa e instala FFmpeg/FFprobe em <app_data>/ffmpeg/bin."""
    data = app_data or app_data_dir()
    target_bin = data / "ffmpeg" / "bin"
    if archive is None:
        cache = data / "ffmpeg" / "ffmpeg-release-essentials.zip"
        info(f"Baixando FFmpeg de {url} ...")
        archive = download_file(url, cache)
    info(f"Extraindo FFmpeg para {target_bin} ...")
    archive = Path(archive)
    if not archive.is_file():
        raise InstallerError(f"Arquivo do FFmpeg não encontrado: {archive}")
    extract_ffmpeg_zip(archive, target_bin)
    ffmpeg_exe = target_bin / _exe_name("ffmpeg")
    try:
        proc = subprocess.run([str(ffmpeg_exe), "-version"], capture_output=True, timeout=60)
        if proc.returncode != 0:
            raise InstallerError("O ffmpeg baixado não executou corretamente.")
    except (OSError, subprocess.SubprocessError) as exc:
        raise InstallerError(f"Falha ao executar o ffmpeg instalado: {exc}") from exc
    return target_bin


# ------------------------------------------------------------------ MediaInfo
def extract_mediainfo_zip(archive: Path, target_bin: Path) -> Path:
    """Extrai MediaInfo.exe (+ LIBCURL.DLL e licença) do zip oficial do CLI."""
    wanted = {name.lower() for name in MEDIAINFO_FILES + MEDIAINFO_LICENSE_FILES}
    found: set[str] = set()
    with zipfile.ZipFile(archive) as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            name = Path(member.filename).name
            if name.lower() not in wanted:
                continue
            target_bin.mkdir(parents=True, exist_ok=True)
            dest = target_bin / name
            with zf.open(member) as src, open(dest, "wb") as dst:
                shutil.copyfileobj(src, dst)
            found.add(name.lower())
    if MEDIAINFO_EXE.lower() not in found:
        raise InstallerError("O zip baixado não contém o MediaInfo.exe (MediaInfo CLI).")
    return target_bin


def find_mediainfo(app_data: Path | None = None) -> Path | None:
    """Localiza o MediaInfo CLI no PATH ou em <app_data>/mediainfo/bin."""
    data = app_data or app_data_dir()
    local_bin = data / "mediainfo" / "bin"
    for name in ("mediainfo", "mediainfo-cli", MEDIAINFO_EXE):
        path = shutil.which(name)
        if path:
            return Path(path)
    for name in (MEDIAINFO_EXE, "mediainfo.exe", "mediainfo"):
        candidate = local_bin / name
        if candidate.is_file():
            return candidate
    return None


def install_mediainfo(app_data: Path | None = None, *, url: str = MEDIAINFO_URL,
                      archive: Path | None = None) -> Path:
    """Baixa e instala o MediaInfo CLI em <app_data>/mediainfo/bin."""
    data = app_data or app_data_dir()
    target_bin = data / "mediainfo" / "bin"
    if archive is None:
        cache = data / "mediainfo" / "mediainfo-cli.zip"
        info(f"Baixando MediaInfo CLI de {url} ...")
        archive = download_file(url, cache)
    info(f"Extraindo MediaInfo CLI para {target_bin} ...")
    archive = Path(archive)
    if not archive.is_file():
        raise InstallerError(f"Arquivo do MediaInfo não encontrado: {archive}")
    extract_mediainfo_zip(archive, target_bin)
    exe = target_bin / MEDIAINFO_EXE
    if os.name == "nt":
        try:
            proc = subprocess.run([str(exe), "--Version"], capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=60)
            output = ((proc.stdout or "") + (proc.stderr or "")).lower()
            if proc.returncode != 0 or "command line" not in output:
                raise InstallerError("O MediaInfo CLI baixado não executou corretamente.")
        except (OSError, subprocess.SubprocessError) as exc:
            raise InstallerError(f"Falha ao executar o MediaInfo CLI instalado: {exc}") from exc
    return target_bin


# ------------------------------------------------------------------ venv/deps
def venv_python(venv: Path) -> Path:
    if os.name == "nt":
        return venv / "Scripts" / "python.exe"
    return venv / "bin" / "python"


def ensure_venv(base_python: str | Path | None = None, venv: Path | None = None) -> Path:
    """Cria (ou reaproveita) o .venv e devolve o caminho do python dele."""
    venv = venv or ROOT / ".venv"
    py = venv_python(venv)
    if py.is_file():
        try:
            probe = subprocess.run([str(py), "-c", "import sys"], capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            probe = None
        if probe is not None and probe.returncode == 0:
            info(f".venv existente reaproveitado ({py}).")
            return py
        info(".venv existente está quebrado; recriando...")
        shutil.rmtree(venv, ignore_errors=True)
    base = str(base_python or sys.executable)
    info(f"Criando .venv com {base} ...")
    proc = subprocess.run([base, "-m", "venv", str(venv)])
    if proc.returncode != 0 or not py.is_file():
        raise InstallerError("Não foi possível criar o ambiente virtual .venv.")
    return py


def install_requirements(venv_py: Path, requirements: Path | None = None) -> None:
    req = requirements or ROOT / "requirements.txt"
    if not req.is_file():
        raise InstallerError(f"requirements.txt não encontrado: {req}")
    info("Atualizando pip...")
    subprocess.run([str(venv_py), "-m", "pip", "install", "--upgrade", "pip"])
    info("Instalando dependências (customtkinter, Pillow, PyInstaller...)...")
    proc = subprocess.run([str(venv_py), "-m", "pip", "install", "-r", str(req)])
    if proc.returncode != 0:
        raise InstallerError(
            "Falha ao instalar as dependências. Verifique a internet/proxy e tente de novo."
        )


def run_script(venv_py: Path, *args: str) -> int:
    """Executa um script do projeto com o python do .venv."""
    proc = subprocess.run([str(venv_py), *args], cwd=str(ROOT))
    return proc.returncode


def build_executable(venv_py: Path) -> Path:
    if run_script(venv_py, "tools/gerar_icone.py") != 0:
        raise InstallerError("Falha ao gerar o ícone do aplicativo.")
    info("Empacotando com PyInstaller (isso pode levar alguns minutos)...")
    proc = subprocess.run(
        [str(venv_py), "-m", "PyInstaller", "--clean", "--noconfirm",
         "MediaReleaseManager.spec"],
        cwd=str(ROOT),
    )
    exe = ROOT / EXE_RELATIVE
    if proc.returncode != 0 or not exe.is_file():
        raise InstallerError("Falha no PyInstaller. Leia as mensagens acima.")
    return exe


# ------------------------------------------------------------------ atalhos
def _ps_quote(text: str) -> str:
    return text.replace("'", "''")


def shortcut_script(exe: Path, *, name: str = APP_TITLE,
                    working_dir: Path | None = None,
                    icon: Path | None = None) -> str:
    """Monta o script PowerShell que cria atalhos na Área de Trabalho e Menu Iniciar."""
    target = _ps_quote(str(exe))
    workdir = _ps_quote(str(working_dir or exe.parent))
    icon_name = _ps_quote(str(icon or exe))
    link_name = _ps_quote(name)
    return f"""$ws = New-Object -ComObject WScript.Shell
$target = '{target}'
$workdir = '{workdir}'
$icon = '{icon_name}'
$desktop = Join-Path ([Environment]::GetFolderPath('Desktop')) '{link_name}.lnk'
$menuDir = Join-Path ([Environment]::GetFolderPath('Programs')) 'Media Release Manager'
New-Item -ItemType Directory -Path $menuDir -Force | Out-Null
$startMenu = Join-Path $menuDir '{link_name}.lnk'
foreach ($path in @($desktop, $startMenu)) {{
    $sc = $ws.CreateShortcut($path)
    $sc.TargetPath = $target
    $sc.WorkingDirectory = $workdir
    $sc.IconLocation = $icon + ',0'
    $sc.Description = '{link_name}'
    $sc.Save()
}}
"""


def create_shortcuts(exe: Path, *, name: str = APP_TITLE,
                     working_dir: Path | None = None,
                     icon: Path | None = None) -> bool:
    """Cria atalhos no Windows. Retorna False quando não aplicável/falhou."""
    if os.name != "nt":
        info("Atalhos ignorados (somente Windows).")
        return False
    powershell = shutil.which("powershell") or shutil.which("pwsh")
    if not powershell:
        info("PowerShell não encontrado; atalhos não foram criados.")
        return False
    script = shortcut_script(exe, name=name, working_dir=working_dir, icon=icon)
    proc = subprocess.run(
        [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        info(f"Não foi possível criar os atalhos: {proc.stderr.strip()}")
        return False
    info(f"Atalhos criados: Área de Trabalho e Menu Iniciar ({name}).")
    return True


# ------------------------------------------------------------------ check
def check_environment(*, app_data: Path | None = None) -> tuple[bool, list[tuple[str, str, str]]]:
    """Verifica tudo que o app precisa. Retorna (ok, [(status, item, detalhe)])."""
    data = app_data or app_data_dir()
    results: list[tuple[str, str, str]] = []
    critical_ok = True

    ok, msg = check_python()
    results.append(("OK" if ok else "FALHA", "Python", msg))
    if not ok:
        critical_ok = False

    tk_ok = has_tkinter(sys.executable)
    results.append(("OK" if tk_ok else "FALHA", "tkinter",
                    "disponível" if tk_ok else "ausente (instale o Python oficial com Tcl/Tk)"))
    if not tk_ok:
        critical_ok = False

    tools = find_ffmpeg(data)
    for tool in FFMPEG_TOOLS:
        path = tools.get(tool)
        results.append(("OK" if path else "FALHA", tool, str(path) if path else "não encontrado"))
        if not path:
            critical_ok = False

    mediainfo_exe = find_mediainfo(data)
    results.append(("OK" if mediainfo_exe else "AVISO", "MediaInfo CLI",
                    str(mediainfo_exe) if mediainfo_exe else
                    "não encontrado (usa FFprobe no mesmo formato)"))

    venv_py = venv_python(ROOT / ".venv")
    venv_ok = venv_py.is_file()
    results.append(("OK" if venv_ok else "AVISO", ".venv",
                    str(venv_py) if venv_ok else "não criado ainda"))
    if venv_ok:
        deps_script = (
            "import importlib,sys;"
            "mods=['customtkinter','PIL'];"
            "missing=[m for m in mods if importlib.util.find_spec(m) is None];"
            "print(','.join(missing));"
            "sys.exit(1 if missing else 0)"
        )
        try:
            proc = subprocess.run([str(venv_py), "-c", deps_script],
                                  capture_output=True, text=True, timeout=120)
            missing = (proc.stdout or "").strip()
            deps_ok = proc.returncode == 0
            detail = "instaladas" if deps_ok else f"faltando no .venv: {missing or '?'}"
        except (OSError, subprocess.SubprocessError) as exc:
            deps_ok = False
            detail = f"erro ao consultar .venv: {exc}"
        results.append(("OK" if deps_ok else "FALHA", "Dependências (.venv)", detail))
        if not deps_ok:
            critical_ok = False
        lib_script = "import importlib.util as u; print('sim' if u.find_spec('libtorrent') else 'nao')"
        try:
            proc = subprocess.run([str(venv_py), "-c", lib_script],
                                  capture_output=True, text=True, timeout=60)
            lt = (proc.stdout or "").strip() == "sim"
        except (OSError, subprocess.SubprocessError):
            lt = False
        results.append(("OK" if lt else "AVISO", "libtorrent",
                        "instalado" if lt else "ausente (fallback interno em Python puro)"))
    else:
        results.append(("AVISO", "Dependências (.venv)", "instale com instalar.bat"))

    exe = ROOT / EXE_RELATIVE
    results.append(("OK" if exe.is_file() else "AVISO", "Executável",
                    str(exe) if exe.is_file() else "não gerado ainda (rode instalar.bat)"))
    return critical_ok, results


def print_check(results: list[tuple[str, str, str]]) -> None:
    for status, item, detail in results:
        print(f"[{status:^5}] {item:<22} {detail}")


# ------------------------------------------------------------------ main
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Instalador do Media Release Manager")
    parser.add_argument("--check", action="store_true",
                        help="apenas verifica o ambiente; não altera nada")
    parser.add_argument("--skip-build", action="store_true",
                        help="não gera o executável com PyInstaller")
    parser.add_argument("--skip-tests", action="store_true", help="pula os testes automáticos")
    parser.add_argument("--no-shortcuts", action="store_true", help="não cria atalhos")
    parser.add_argument("--no-ffmpeg", action="store_true",
                        help="não baixa FFmpeg (falha se não estiver instalado)")
    parser.add_argument("--ffmpeg-zip", type=Path, default=None,
                        help="usa um ffmpeg-release-essentials.zip local em vez de baixar")
    parser.add_argument("--no-mediainfo", action="store_true",
                        help="não baixa o MediaInfo CLI (o relatório usa o FFprobe)")
    parser.add_argument("--mediainfo-zip", type=Path, default=None,
                        help="usa um MediaInfo_CLI_*_Windows_x64.zip local em vez de baixar")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    print("=" * 62)
    print(f" {APP_TITLE} — instalador")
    print("=" * 62)

    if args.check:
        ok, results = check_environment()
        print()
        print_check(results)
        print("-" * 62)
        print("Resultado: " + ("ambiente pronto." if ok else
                               "faltam itens obrigatórios; rode instalar.bat."))
        return 0 if ok else 1

    try:
        # 1. Python + tkinter
        step(1, 7, "Verificando Python e tkinter")
        ok, msg = check_python()
        info(msg)
        if not ok:
            raise InstallerError(msg)
        if not has_tkinter(sys.executable):
            raise InstallerError(
                "tkinter não está disponível neste Python. "
                "Rode instalar.bat (ele instala o Python 3.13 oficial com Tcl/Tk)."
            )

        # 2. FFmpeg
        step(2, 8, "Verificando FFmpeg/FFprobe")
        tools = find_ffmpeg()
        if tools.get("ffmpeg") and tools.get("ffprobe"):
            info(f"FFmpeg já disponível: {tools['ffmpeg']}")
        elif args.no_ffmpeg:
            raise InstallerError(
                "FFmpeg/FFprobe não encontrados e --no-ffmpeg foi informado."
            )
        else:
            info("FFmpeg/FFprobe não encontrados; instalando localmente...")
            target_bin = install_ffmpeg(archive=args.ffmpeg_zip)
            info(f"FFmpeg instalado em {target_bin} (o app encontra automaticamente).")

        # 3. MediaInfo CLI (opcional: garante o relatório idêntico ao programa)
        step(3, 8, "Verificando MediaInfo CLI embutido")
        mediainfo_exe = find_mediainfo()
        if mediainfo_exe:
            info(f"MediaInfo CLI já disponível: {mediainfo_exe}")
        elif args.no_mediainfo:
            info("MediaInfo CLI ignorado (--no-mediainfo); o relatório usará o FFprobe.")
        else:
            info("MediaInfo CLI não encontrado; instalando localmente...")
            mi_bin = install_mediainfo(archive=args.mediainfo_zip)
            info(f"MediaInfo CLI instalado em {mi_bin} (o app encontra automaticamente).")

        # 4. .venv + dependências
        step(4, 8, "Preparando ambiente virtual e dependências")
        venv_py = ensure_venv()
        install_requirements(venv_py)

        # 5. Diagnóstico
        step(5, 8, "Executando diagnóstico do ambiente")
        diag_code = run_script(venv_py, "diagnostico.py")
        if diag_code != 0:
            info("Aviso: diagnostico.py reportou pendências, veja acima.")

        # 6. Testes
        step(6, 8, "Executando testes automáticos")
        if args.skip_tests:
            info("Testes ignorados (--skip-tests).")
        elif run_script(venv_py, "-m", "unittest", "discover", "-s", "tests", "-t", ".") != 0:
            raise InstallerError("Os testes automáticos falharam; instalação interrompida.")

        # 7. Executável
        step(7, 8, "Gerando executável")
        exe = ROOT / EXE_RELATIVE
        if args.skip_build:
            info("Build ignorado (--skip-build).")
            exe = None
        else:
            exe = build_executable(venv_py)
            info(f"Executável pronto: {exe}")

        # 8. Atalhos
        step(8, 8, "Criando atalhos")
        if args.no_shortcuts:
            info("Atalhos ignorados (--no-shortcuts).")
        elif exe is not None:
            create_shortcuts(exe, icon=ROOT / "resources" / "icons" / "app.ico")
        else:
            info("Sem executável gerado nesta execução; atalhos não criados.")

    except InstallerError as exc:
        print(f"\nERRO: {exc}")
        return 1
    except KeyboardInterrupt:
        print("\nInstalação cancelada pelo usuário.")
        return 130

    print("\n" + "=" * 62)
    print(" Instalação concluída!")
    if exe is not None:
        print(f" Executável: {exe}")
    else:
        print(" Para abrir sem gerar .exe: execute executar.bat")
    print("=" * 62)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
