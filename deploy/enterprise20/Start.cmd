@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if exist "%SystemRoot%\py.exe" (
  "%SystemRoot%\py.exe" -3 -IB -X utf8 deploy\enterprise20\offline.py %*
) else (
  py.exe -3 -IB -X utf8 deploy\enterprise20\offline.py %*
)
exit /b %errorlevel%
