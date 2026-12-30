@echo off
cd /d "%~dp0"
if exist "D:\Program Files\antigravity\temp" (
    set "TEMP=D:\Program Files\antigravity\temp"
    set "TMP=D:\Program Files\antigravity\temp"
)
if not exist "%~dp0.venv\Scripts\pythonw.exe" (
    if exist "%~dp0MinimalWeatherWidget.exe" (
        start "" "%~dp0MinimalWeatherWidget.exe"
        exit /b 0
    )
    echo [Error] .venv not found. Please run the setup script first.
    pause
    exit /b 1
)
for %%F in ("%~dp0*.vbs") do (
    start "" wscript.exe //B "%%~fF"
    exit /b 0
)
powershell -NoProfile -WindowStyle Hidden -Command "Start-Process -FilePath '%~dp0.venv\Scripts\pythonw.exe' -ArgumentList '\"%~dp0weather_widget.py\"' -WorkingDirectory '%~dp0' -WindowStyle Hidden"
exit /b 0
