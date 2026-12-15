@echo off
setlocal
cd /d "%~dp0.." || exit /b 1
set "launcher=%SystemRoot%\py.exe"
if not exist "%launcher%" set "launcher=py.exe"
"%launcher%" -3 -IB -X utf8 de-server/sales/launch.py %*
set "rc=%errorlevel%"
if not "%rc%"=="0" if "%~1"=="" pause
exit /b %rc%
