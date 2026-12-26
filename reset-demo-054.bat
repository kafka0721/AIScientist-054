@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title 重置 AIScientist-054 答辩示范数据
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\reset-demo-data.ps1"
echo.
pause
endlocal
