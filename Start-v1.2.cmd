@echo off
setlocal
cd /d "%~dp0"
set "PATH=%SystemRoot%\System32;%SystemRoot%;%PATH%"
"%SystemRoot%\System32\chcp.com" 65001 >nul
if not defined WEY_DE_NODE_DIR if exist "D:\DevTool\Environment\Node\v26.14.0\node.exe" set "WEY_DE_NODE_DIR=D:\DevTool\Environment\Node\v26.14.0"
if defined WEY_DE_NODE_DIR set "PATH=%WEY_DE_NODE_DIR%;%PATH%"
"%SystemRoot%\System32\where.exe" node.exe >nul 2>&1 || (echo Node.js required. Set WEY_DE_NODE_DIR. & pause & exit /b 3)
py -3 -IB -X utf8 de-server/resident/start.py
if errorlevel 1 (pause & exit /b 1)
