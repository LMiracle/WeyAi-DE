@echo off
cd /d "%~dp0"
py -3 -IB -X utf8 deploy/enterprise16/trial.py
if errorlevel 1 pause
