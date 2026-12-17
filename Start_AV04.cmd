@echo off
setlocal
cd /d "%~dp0"
call "%~dp0Start_Conference.cmd" --showcase %*
exit /b %ERRORLEVEL%
