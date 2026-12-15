@echo off
setlocal
cd /d "%~dp0.."
set "AUTOOPEN=--open"
if /i "%~1"=="--no-browser" set "AUTOOPEN="
call "%~dp0windows-python.cmd" start %AUTOOPEN%
set "RC=%errorlevel%"
if not "%RC%"=="0" if not defined DE_DEMO_NONINTERACTIVE pause
exit /b %RC%
