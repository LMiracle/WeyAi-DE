@echo off
setlocal
cd /d "%~dp0.."
py.exe -3 -IB -X utf8 "%~dp0onboard.py" stop
if errorlevel 1 pause
