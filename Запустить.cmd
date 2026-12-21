@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
"Runtime\python.exe" -B -X utf8 "App\portable.py"
if errorlevel 1 pause
