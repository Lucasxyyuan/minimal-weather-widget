@echo off
cd /d "%~dp0"
if exist "D:\Program Files\antigravity\temp" (
    set "UV_CACHE_DIR=D:\Program Files\antigravity\temp\uv-cache"
    set "PIP_CACHE_DIR=D:\Program Files\antigravity\temp\pip-cache"
    set "TEMP=D:\Program Files\antigravity\temp"
    set "TMP=D:\Program Files\antigravity\temp"
) else (
    if not exist "%~dp0build_temp" mkdir "%~dp0build_temp"
    set "TEMP=%~dp0build_temp"
    set "TMP=%~dp0build_temp"
)
echo [1/2] Installing PyInstaller...
where uv >nul 2>nul
if %ERRORLEVEL% EQU 0 (
    uv pip install --python "%~dp0.venv\Scripts\python.exe" pyinstaller
) else (
    "%~dp0.venv\Scripts\python.exe" -m pip install pyinstaller
)
echo [2/2] Building standalone WeatherAlertWidget.exe...
"%~dp0.venv\Scripts\pyinstaller.exe" --noconfirm --noconsole --onefile --name "WeatherAlertWidget" --distpath "%~dp0dist" --workpath "%~dp0build_temp" --specpath "%~dp0build_temp" "%~dp0weather_widget.py"
echo [OK] Build finished: "%~dp0dist\WeatherAlertWidget.exe"
pause
