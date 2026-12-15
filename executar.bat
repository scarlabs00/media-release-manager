@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title Media Release Manager

set "PYEXE="
if exist ".venv\Scripts\python.exe" set "PYEXE=.venv\Scripts\python.exe"

if not defined PYEXE (
    py -3.13 -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PYEXE=py -3.13"
)
if not defined PYEXE (
    py -3 -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PYEXE=py -3"
)
if not defined PYEXE (
    py -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PYEXE=py"
)
if not defined PYEXE (
    python -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PYEXE=python"
)
if not defined PYEXE goto :sem_python

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Criando ambiente virtual com %PYEXE% ...
    %PYEXE% -m venv .venv
    if not exist ".venv\Scripts\python.exe" goto :erro_venv
    echo [2/3] Instalando dependencias...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto :erro_deps
)

echo [3/3] Verificando ambiente...
".venv\Scripts\python.exe" diagnostico.py

echo.
echo Iniciando o Media Release Manager...
".venv\Scripts\python.exe" main.py
if errorlevel 1 (
    echo.
    echo O aplicativo terminou com erro. Leia a mensagem acima.
    pause
)
exit /b 0

:sem_python
echo ============================================================
echo  Python NAO encontrado no Windows.
echo  (o "python" atual e apenas o atalho da Microsoft Store)
echo ============================================================
echo.
echo  Opcao A - rapida, no PowerShell ou Prompt de Comando:
echo      winget install -e --id Python.Python.3.13
echo    Depois FECHE e ABRA de novo este executar.bat ^(ou aperte
echo    a tecla Windows, digite PowerShell^).
echo.
echo  Opcao B - instalador oficial:
echo      https://www.python.org/downloads/windows/
echo    Baixe Python 3.13.x e marque "Add python.exe to PATH".
echo.
echo  Dica: se o Windows abrir a Microsoft Store ao digitar "python",
echo  desative o alias em Configuracoes ^> Aplicativos ^>
echo  Aliases de execucao do aplicativo ^> python.exe.
echo ============================================================
pause
exit /b 1

:erro_venv
echo ERRO: nao foi possivel criar o .venv com "%PYEXE%".
echo Tente instalar/reparar o Python 3.13 e rodar novamente.
pause
exit /b 1

:erro_deps
echo ERRO: falha ao instalar as dependencias ^(verifique internet/proxy^).
pause
exit /b 1
