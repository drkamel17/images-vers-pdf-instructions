@echo off
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "app\main.py"
    goto :eof
)

where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw "app\main.py"
) else (
    python "app\main.py"
)

endlocal
