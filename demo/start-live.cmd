@echo off
setlocal
cd /d "%~dp0.."
py.exe -3 -IB -X utf8 "%~dp0live.py" start --open
set "RC=%errorlevel%"
if not "%RC%"=="0" pause
exit /b %RC%
