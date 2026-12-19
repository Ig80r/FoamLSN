@echo off
setlocal
cd /d "%~dp0"
set "QT_BOOT=import sys;sys.path.insert(0,sys.argv.pop(1));from main_qt import launch;raise SystemExit(launch())"
if exist "%~dp0build\qt-deps\PySide6\QtWidgets.pyd" if exist "%LOCALAPPDATA%\Programs\FoamStudio\app\runtime\pythonw.exe" (
    start "" "%LOCALAPPDATA%\Programs\FoamStudio\app\runtime\pythonw.exe" -c "%QT_BOOT%" "%~dp0." %*
    exit /b 0
)
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" main_qt.py %*
) else (
    python main_qt.py %*
)
if errorlevel 1 (
    echo Confira as dependencias em ui_qt\README.md
    pause
)
