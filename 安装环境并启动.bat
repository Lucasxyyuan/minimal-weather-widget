@echo off
cd /d "%~dp0"
if exist "D:\Program Files\antigravity\temp" (
    set "UV_CACHE_DIR=D:\Program Files\antigravity\temp\uv-cache"
    set "PIP_CACHE_DIR=D:\Program Files\antigravity\temp\pip-cache"
    set "TEMP=D:\Program Files\antigravity\temp"
    set "TMP=D:\Program Files\antigravity\temp"
)
echo ====================================================
echo   Minimalist Weather Widget - Environment Setup
echo ====================================================
where uv >nul 2>nul
if %ERRORLEVEL% EQU 0 (
    echo [1/2] Creating .venv with uv...
    if not exist ".venv" uv venv .venv
    echo [2/2] Installing PyQt6...
    uv pip install --python "%~dp0.venv\Scripts\python.exe" -r requirements.txt
) else (
    echo [1/2] Creating .venv with Python...
    if not exist ".venv" python -m venv .venv
    echo [2/2] Installing PyQt6...
    "%~dp0.venv\Scripts\python.exe" -m pip install -r requirements.txt
)
if %ERRORLEVEL% NEQ 0 (
    echo [Error] Failed to install dependencies. Please ensure Python 3.10+ is installed.
    pause
    exit /b 1
)
echo [OK] Setup complete! Launching widget silently...
for %%F in ("%~dp0*.vbs") do (
    start "" wscript.exe //B "%%~fF"
    exit /b 0
)
powershell -NoProfile -WindowStyle Hidden -Command "Start-Process -FilePath '%~dp0.venv\Scripts\pythonw.exe' -ArgumentList '\"%~dp0weather_widget.py\"' -WorkingDirectory '%~dp0' -WindowStyle Hidden"
exit /b 0
