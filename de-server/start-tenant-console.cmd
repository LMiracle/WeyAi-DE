@echo off
setlocal
cd /d "%~dp0.."
py -3 -IB -X utf8 de-server/tenant/manage.py sample || goto :error
py -3 -IB -X utf8 de-server/tenant/manage.py serve --open || goto :error
exit /b 0
:error
pause
exit /b 1
