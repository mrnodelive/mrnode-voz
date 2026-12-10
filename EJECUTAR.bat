@echo off
cd /d "%~dp0"

set PY=
py -3.13 --version >nul 2>nul && set PY=py -3.13
if not defined PY (
    py -3.12 --version >nul 2>nul && set PY=py -3.12
)
if not defined PY (
    echo No encuentro Python 3.13. Abre una terminal y escribe:  py install 3.13
    pause
    exit /b 1
)

%PY% main.py
if errorlevel 1 pause
