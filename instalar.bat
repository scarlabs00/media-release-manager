@echo off
chcp 65001 >nul
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
title Media Release Manager - instalador

set "PYEXE="
set "CHECKONLY="
if /I "%~1"=="--check" set "CHECKONLY=1"
if /I "%~1"=="check" set "CHECKONLY=1"

echo ============================================================
echo  Media Release Manager - instalador
echo ============================================================

call :detect_python

if not defined PYEXE if defined CHECKONLY goto :sem_python_check
if defined PYEXE goto :run_installer

echo.
echo Python 3.10+ nao encontrado neste computador.
echo Vou tentar instalar o Python 3.13 automaticamente...

where winget >nul 2>nul
if not errorlevel 1 (
    echo.
    echo [1/3] Tentando instalar pelo winget: Python.Python.3.13 ...
    winget install -e --id Python.Python.3.13 --silent --accept-package-agreements --accept-source-agreements
    call :detect_python
)

if defined PYEXE goto :run_installer

echo.
echo [2/3] Baixando o instalador oficial do Python 3.13.9 (python.org)...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $u='https://www.python.org/ftp/python/3.13.9/python-3.13.9-amd64.exe'; $o=Join-Path $env:TEMP 'python-3.13.9-amd64.exe'; Invoke-WebRequest -Uri $u -OutFile $o -UseBasicParsing; Start-Process -FilePath $o -ArgumentList '/quiet InstallAllUsers=0 PrependPath=1 Include_pip=1 Include_tcltk=1 Include_launcher=1 Include_test=0' -Wait"
if errorlevel 1 (
    echo ERRO: falha ao baixar/instalar o Python automaticamente.
    goto :erro_python
)

call :detect_python
if not defined PYEXE goto :erro_python

:run_installer
echo.
echo Python selecionado: %PYEXE%
echo.
"%PYEXE%" "%~dp0tools\instalar.py" %*
if errorlevel 1 (
    echo.
    echo A instalacao/verificacao terminou com erro. Veja as mensagens acima.
    if not defined CHECKONLY pause
    exit /b 1
)
echo.
if not defined CHECKONLY pause
exit /b 0

rem ------------------------------------------------------------------
:detect_python
set "PYEXE="

if exist ".venv\Scripts\python.exe" set "PYEXE=%CD%\.venv\Scripts\python.exe"

if not defined PYEXE (
    for /f "usebackq delims=" %%i in (`py -3.13 -c "import sys;print(sys.executable)" 2^>nul`) do set "PYEXE=%%i"
)
if not defined PYEXE (
    for /f "usebackq delims=" %%i in (`py -3.12 -c "import sys;print(sys.executable)" 2^>nul`) do set "PYEXE=%%i"
)
if not defined PYEXE (
    for /f "usebackq delims=" %%i in (`py -3 -c "import sys;print(sys.executable)" 2^>nul`) do set "PYEXE=%%i"
)
if not defined PYEXE (
    for /f "usebackq delims=" %%i in (`python -c "import sys;print(sys.executable)" 2^>nul`) do (
        echo %%i | find /I "WindowsApps" >nul || set "PYEXE=%%i"
    )
)
if not defined PYEXE if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not defined PYEXE if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PYEXE if exist "%ProgramFiles%\Python313\python.exe" set "PYEXE=%ProgramFiles%\Python313\python.exe"
if not defined PYEXE if exist "%ProgramFiles%\Python312\python.exe" set "PYEXE=%ProgramFiles%\Python312\python.exe"

if defined PYEXE (
    "%PYEXE%" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
    if errorlevel 1 set "PYEXE="
)
exit /b 0

rem ------------------------------------------------------------------
:sem_python_check
echo.
echo [FALHA] Python 3.10+ nao encontrado.
echo         Rode instalar.bat sem argumentos para instalar automaticamente.
echo.
exit /b 1

:erro_python
echo.
echo ============================================================
echo  Python NAO encontrado e a instalacao automatica falhou.
echo ============================================================
echo.
echo  Opcao A - winget (Prompt de Comando ou PowerShell):
echo      winget install -e --id Python.Python.3.13
echo.
echo  Opcao B - instalador oficial:
echo      https://www.python.org/downloads/windows/
echo    Marque "Add python.exe to PATH" e mantenha "tcl/tk and IDLE" marcado.
echo.
echo  Depois FECHE e ABRA novamente o instalar.bat.
echo ============================================================
pause
exit /b 1
