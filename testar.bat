@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Media Release Manager - testes

set "PY=py"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"

echo === Diagnostico de ambiente ===
%PY% diagnostico.py
echo.
echo === Testes automaticos ===
%PY% -m unittest discover -s tests -t . -v
if errorlevel 1 (
    echo.
    echo Alguns testes falharam.
    pause
    exit /b 1
)
echo.
echo Todos os testes passaram.
pause
exit /b 0
