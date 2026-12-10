@echo off
cd /d "%~dp0"
regsvr32 /u /s "UnityCapture\UnityCaptureFilter32.dll"
regsvr32 /u /s "UnityCapture\UnityCaptureFilter64.dll"
exit /b 0
