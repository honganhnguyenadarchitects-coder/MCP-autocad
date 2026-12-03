@echo off
chcp 65001 >nul
echo Dang cai dat AutoCAD MCP...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
echo.
pause
