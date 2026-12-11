@echo off
cd /d "%~dp0"
if exist "D:\Program Files\antigravity\temp" (
    set "TEMP=D:\Program Files\antigravity\temp"
    set "TMP=D:\Program Files\antigravity\temp"
)
if not exist "%~dp0.venv\Scripts\pythonw.exe" (
    echo [Error] .venv not found. Please run the setup script first.
    pause
    exit /b 1
)
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0weather_widget.py"
