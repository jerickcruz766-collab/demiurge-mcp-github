@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -IfNeeded
if errorlevel 1 (
    echo.
    echo No se pudo abrir Demiurge. Revisa el mensaje anterior.
    pause
    exit /b 1
)
exit /b 0
