@echo off
setlocal
set "FOAMLSN_ROOT=%~dp0."
set "FOAMLSN_BOOT=import sys; sys.path.insert(0, sys.argv.pop(1)); from foamstudio.__main__ import main; raise SystemExit(main())"
if exist "%~dp0.venv\Scripts\pythonw.exe" (
    start "" "%~dp0.venv\Scripts\pythonw.exe" -c "%FOAMLSN_BOOT%" "%FOAMLSN_ROOT%"
    exit /b 0
)
if exist "%LOCALAPPDATA%\Programs\FoamStudio\app\runtime\pythonw.exe" (
    start "" "%LOCALAPPDATA%\Programs\FoamStudio\app\runtime\pythonw.exe" -c "%FOAMLSN_BOOT%" "%FOAMLSN_ROOT%"
    exit /b 0
)
where pythonw.exe >nul 2>nul
if not errorlevel 1 (
    start "" pythonw.exe -c "%FOAMLSN_BOOT%" "%FOAMLSN_ROOT%"
    exit /b 0
)
echo Instale Python 3.12 ou superior com Tkinter, ou use a instalacao existente do FoamStudio.
pause
exit /b 1
