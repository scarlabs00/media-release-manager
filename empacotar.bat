@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title Media Release Manager - empacotar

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
    python -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PYEXE=python"
)
if not defined PYEXE goto :sem_python

if not exist ".venv\Scripts\python.exe" (
    echo [1/5] Criando ambiente virtual com %PYEXE% ...
    %PYEXE% -m venv .venv
    if not exist ".venv\Scripts\python.exe" goto :erro_venv
)

echo [2/5] Instalando/atualizando dependencias...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :erro_deps

echo [3/5] Gerando icone...
".venv\Scripts\python.exe" tools\gerar_icone.py
if errorlevel 1 goto :erro_icone

echo [4/5] Rodando testes...
".venv\Scripts\python.exe" -m unittest discover -s tests -t .
if errorlevel 1 goto :erro_testes

echo [5/5] Empacotando com PyInstaller...
".venv\Scripts\python.exe" -m PyInstaller --clean --noconfirm MediaReleaseManager.spec
if errorlevel 1 goto :erro_build

echo.
echo ============================================================
echo  Build concluido!
echo  Executavel: dist\MediaReleaseManager\MediaReleaseManager.exe
echo ============================================================
pause
exit /b 0

:sem_python
echo ERRO: Python nao encontrado. Instale o Python 3.13 (https://www.python.org/downloads/windows/).
pause
exit /b 1

:erro_venv
echo ERRO: nao foi possivel criar o .venv.
pause
exit /b 1

:erro_deps
echo ERRO: falha ao instalar as dependencias.
pause
exit /b 1

:erro_icone
echo ERRO: falha ao gerar o icone.
pause
exit /b 1

:erro_testes
echo ERRO: alguns testes falharam; build cancelado.
pause
exit /b 1

:erro_build
echo ERRO: falha no PyInstaller. Leia a mensagem acima.
pause
exit /b 1
