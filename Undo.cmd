@echo off
chcp 65001 >nul
py -3.12 "%~dp0update_ui.py" --undo
pause
