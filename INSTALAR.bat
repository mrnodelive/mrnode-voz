@echo off
chcp 65001 >nul
cd /d "%~dp0"
title MRnode voz - Instalar librerias
echo ============================================
echo   MRnode voz - instalando librerias
echo ============================================
echo.

set PY=
py -3.13 --version >nul 2>nul && set PY=py -3.13
if not defined PY (
    py -3.12 --version >nul 2>nul && set PY=py -3.12
)
if not defined PY (
    echo No encuentro Python 3.13. Abre una terminal y escribe:  py install 3.13
    echo Luego vuelve a abrir este archivo.
    pause
    exit /b 1
)

echo Usando:
%PY% --version
echo.
%PY% -m pip install --upgrade pip
%PY% -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo Algo fallo en la instalacion de voz y audio. Copia el mensaje de arriba y pasamelo.
    pause
    exit /b 1
)

echo.
echo Instalando las librerias de la camara virtual (opcional)...
%PY% -m pip install -r requirements-camara.txt
if errorlevel 1 (
    echo.
    echo La libreria de camara no se pudo instalar. El filtro de voz funciona igual.
    echo Copia el mensaje de arriba y pasamelo para arreglar la camara.
)

echo.
echo Instalando las librerias de subtitulos (opcional)...
%PY% -m pip install -r requirements-subtitulos.txt
if errorlevel 1 (
    echo.
    echo Los subtitulos no se pudieron instalar. El filtro y la camara funcionan igual.
    echo Copia el mensaje de arriba y pasamelo para arreglar los subtitulos.
)

echo.
echo Instalando la libreria del audio del escritorio (opcional)...
%PY% -m pip install -r requirements-escritorio.txt
if errorlevel 1 (
    echo.
    echo El audio del escritorio no se pudo instalar. Lo demas funciona igual.
)

echo.
echo Listo. Ahora abre EJECUTAR.bat
pause
