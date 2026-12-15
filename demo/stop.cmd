@echo off
setlocal
cd /d "%~dp0.."
call "%~dp0windows-python.cmd" stop
set "RC=%errorlevel%"
if not "%RC%"=="0" if not defined DE_DEMO_NONINTERACTIVE pause
exit /b %RC%
