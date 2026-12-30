@echo off
cd /d "%~dp0"
python tui.py
if errorlevel 1 (
  py tui.py
)
