@echo off
chcp 65001 >nul
cd /d "%~dp0"
title MRnode voz - construir instalador .exe
echo ============================================
echo   Construyendo MRnode-voz-instalador.exe
echo ============================================

set PY=
py -3.13 --version >nul 2>nul && set PY=py -3.13
if not defined PY (
    echo No encuentro Python 3.13. Instalalo con:  py install 3.13
    pause & exit /b 1
)

echo.
echo [1/3] Instalando librerias y PyInstaller...
%PY% -m pip install -r requirements-exe.txt
if errorlevel 1 ( echo Fallo pip. Copia el mensaje y pasamelo. & pause & exit /b 1 )

echo.
echo [2/3] Creando el programa (carpeta dist\MRnode voz)...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
%PY% -m PyInstaller --noconfirm --clean --windowed --name "MRnode voz" ^
  --icon recursos\logo.ico ^
  --add-data "recursos;recursos" ^
  --collect-all vosk --collect-all sounddevice --collect-all pyvirtualcam ^
  --collect-submodules cv2 --hidden-import pyaudiowpatch --hidden-import PIL ^
  main.py
if errorlevel 1 ( echo Fallo PyInstaller. Copia el mensaje y pasamelo. & pause & exit /b 1 )

echo.
echo [3/3] Creando el instalador con Inno Setup...
set ISCC=
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC (
    echo No tienes Inno Setup. Descargalo gratis de https://jrsoftware.org/isdl.php , instalalo
    echo y vuelve a abrir este archivo. El programa ya quedo creado en dist\MRnode voz
    start "" "https://jrsoftware.org/isdl.php"
    pause & exit /b 1
)
"%ISCC%" instalador\MRnode-voz.iss
if errorlevel 1 ( echo Fallo Inno Setup. Copia el mensaje y pasamelo. & pause & exit /b 1 )

echo.
echo ============================================
echo  LISTO:  salida\MRnode-voz-instalador.exe
echo ============================================
explorer salida
pause
