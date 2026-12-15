@echo off
setlocal
cd /d "%~dp0.."
echo Local onboarding starts in draft. Only a manually sent approved demo question uses the paid model.
py.exe -3 -IB -X utf8 "%~dp0onboard.py" start --open
if errorlevel 1 pause
