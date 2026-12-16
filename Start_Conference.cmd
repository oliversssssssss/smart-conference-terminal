@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%CD%\python"
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
    echo Run powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1 first.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m conference.gui %*
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" pause
exit /b %RESULT%
