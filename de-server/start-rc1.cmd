@echo off
setlocal
cd /d "%~dp0.."
py -3 -IB -X utf8 de-server/rc1/launch.py
if errorlevel 1 pause
