@echo off
cd /d "%~dp0"
py -3 -IB -X utf8 de-server/resident/team_start.py
if errorlevel 1 pause
