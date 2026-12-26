@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title 停止 AIScientist-054 服务
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\stop-054.ps1" %*
echo.
pause
endlocal
