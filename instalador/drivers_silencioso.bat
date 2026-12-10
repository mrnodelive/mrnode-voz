@echo off
rem Lo ejecuta el instalador de MRnode voz (ya con permisos de administrador). Sin preguntas.
cd /d "%~dp0"
set "LOG=%TEMP%\mrnode_drivers.log"
echo Instalando camara virtual... > "%LOG%"
if exist "UnityCapture\UnityCaptureFilter64.dll" (
  regsvr32 /s "UnityCapture\UnityCaptureFilter32.dll"
  regsvr32 /s "UnityCapture\UnityCaptureFilter64.dll"
)
set "TMPD=%TEMP%\mrnode_vbcable"
if exist "%TMPD%" rmdir /s /q "%TMPD%"
mkdir "%TMPD%"
echo Descargando VB-CABLE... >> "%LOG%"
powershell -NoProfile -Command "try { [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri 'https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack43.zip' -OutFile '%TMPD%\vbcable.zip'; Expand-Archive -Force '%TMPD%\vbcable.zip' '%TMPD%\x'; exit 0 } catch { Write-Host $_.Exception.Message; exit 1 }" >> "%LOG%" 2>&1
if exist "%TMPD%\x\VBCABLE_Setup_x64.exe" (
  "%TMPD%\x\VBCABLE_Setup_x64.exe" -i -h
  exit /b 0
)
exit /b 2
