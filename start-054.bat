@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title AIScientist-054 科技文献检索与综述线索生成系统
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start-054.ps1" %*
echo.
pause
endlocal
