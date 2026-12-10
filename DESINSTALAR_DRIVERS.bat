@echo off
chcp 65001 >nul
title MRnode voz - quitar camara virtual
net session >nul 2>&1
if %errorlevel% NEQ 0 (
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
cd /d "%~dp0"
regsvr32 /u /s "componentes\UnityCapture\UnityCaptureFilter32.dll"
regsvr32 /u /s "componentes\UnityCapture\UnityCaptureFilter64.dll"
echo Camara virtual quitada.
echo Para quitar VB-CABLE: Configuracion de Windows ^> Aplicaciones ^> "VB-Audio Virtual Cable" ^> Desinstalar.
pause
