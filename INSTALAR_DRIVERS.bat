@echo off
chcp 65001 >nul
title MRnode voz - instalar camara y microfono virtuales
setlocal

:: --- pedir permisos de administrador (Windows los exige para instalar drivers) ---
net session >nul 2>&1
if %errorlevel% NEQ 0 (
  echo Pidiendo permisos de administrador...
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
cd /d "%~dp0"

echo ============================================================
echo  MRnode voz - componentes virtuales
echo   1) Camara virtual  : Unity Capture (incluida, licencia MIT)
echo   2) Microfono virtual: VB-CABLE (se descarga de vb-audio.com)
echo ============================================================
echo.

echo [1/2] Instalando la camara virtual "Unity Video Capture"...
if not exist "componentes\UnityCapture\UnityCaptureFilter64.dll" (
  echo   No se encuentra componentes\UnityCapture. Extrae TODO el zip antes de ejecutar.
  goto cable
)
regsvr32 /s "componentes\UnityCapture\UnityCaptureFilter32.dll"
regsvr32 /s "componentes\UnityCapture\UnityCaptureFilter64.dll"
if %errorlevel% NEQ 0 (
  echo   Hubo un problema registrando la camara. Copia el mensaje y avisame.
) else (
  echo   Camara virtual lista.
)

:cable
echo.
echo [2/2] Instalando el microfono virtual VB-CABLE...
set "TMPD=%TEMP%\mrnode_vbcable"
if exist "%TMPD%" rmdir /s /q "%TMPD%"
mkdir "%TMPD%"
echo   Descargando desde vb-audio.com (unos 1-2 MB)...
powershell -NoProfile -Command "try { [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri 'https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack43.zip' -OutFile '%TMPD%\vbcable.zip'; Expand-Archive -Force '%TMPD%\vbcable.zip' '%TMPD%\x'; exit 0 } catch { Write-Host $_.Exception.Message; exit 1 }"
if %errorlevel% NEQ 0 goto cablemanual
if not exist "%TMPD%\x\VBCABLE_Setup_x64.exe" goto cablemanual

echo   Instalando (puede parpadear la pantalla unos segundos)...
"%TMPD%\x\VBCABLE_Setup_x64.exe" -i -h
echo   VB-CABLE instalado. Si no aparece "CABLE Input" en Windows, reinicia el computador.
goto opcional

:cablemanual
echo   No pude descargarlo automaticamente. Se abrira la pagina oficial:
echo   descarga el zip, extraelo y ejecuta VBCABLE_Setup_x64.exe como administrador.
start "" "https://vb-audio.com/Cable/"

:opcional
echo.
echo [Opcional] Segundo cable virtual (CABLE-A) para censurar lo que dicen los demas en llamadas.
set /p CABLEA="Instalarlo ahora? (s/n): "
if /i not "%CABLEA%"=="s" goto fin2
set "TMPA=%TEMP%\mrnode_vbcable_a"
if exist "%TMPA%" rmdir /s /q "%TMPA%"
mkdir "%TMPA%"
powershell -NoProfile -Command "try { [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri 'https://download.vb-audio.com/Download_CABLE/VBCABLE_A_Driver_Pack43.zip' -OutFile '%TMPA%\a.zip'; Expand-Archive -Force '%TMPA%\a.zip' '%TMPA%\x'; exit 0 } catch { Write-Host $_.Exception.Message; exit 1 }"
if %errorlevel% NEQ 0 goto cableamanual
if not exist "%TMPA%\x\VBCABLE_A_Setup_x64.exe" goto cableamanual
"%TMPA%\x\VBCABLE_A_Setup_x64.exe" -i -h
echo   CABLE-A instalado.
goto fin2
:cableamanual
echo   No pude descargarlo solo. Se abrira la pagina: busca "VB-CABLE A+B" y ejecuta el setup como administrador.
start "" "https://vb-audio.com/Cable/"
:fin2
rmdir /s /q "%TMPA%" >nul 2>&1

:fin
rmdir /s /q "%TMPD%" >nul 2>&1
echo.
echo ============================================================
echo  Listo. Reinicia el computador si Windows lo pide.
echo  Luego abre MRnode voz con EJECUTAR.bat
echo ============================================================
pause
