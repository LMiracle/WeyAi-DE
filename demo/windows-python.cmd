@echo off
setlocal
rem Resolve a native Windows Python, without installing anything or modifying PATH.
if defined WEYAI_DE_PYTHON goto configured
if exist "D:\DevTool\Environment\Python\Python3\python.exe" goto workstation
py.exe -3 -I -c "import sys;sys.exit(sys.version_info[:2] < (3,11))" >nul 2>&1
if not errorlevel 1 goto launcher
python.exe -I -c "import sys;sys.exit(sys.version_info[:2] < (3,11))" >nul 2>&1
if not errorlevel 1 goto onpath
echo Windows Python 3.11+ required. Set WEYAI_DE_PYTHON to python.exe. 1>&2
exit /b 2
:launcher
py.exe -3 -IB -X utf8 "%~dp0launch.py" %*
exit /b %errorlevel%
:workstation
set "WEYAI_DE_PYTHON=D:\DevTool\Environment\Python\Python3\python.exe"
:configured
"%WEYAI_DE_PYTHON%" -IB -X utf8 "%~dp0launch.py" %*
exit /b %errorlevel%
:onpath
python.exe -IB -X utf8 "%~dp0launch.py" %*
exit /b %errorlevel%