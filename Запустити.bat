@echo off
title Studio Momentiv
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Studio is not installed yet. Run the install file first.
  pause
  exit /b 1
)
rem The studio opens in its own window; no console stays open.
if exist ".venv\Scripts\pythonw.exe" (
  start "" ".venv\Scripts\pythonw.exe" run_studio.py
  exit /b 0
)
".venv\Scripts\python.exe" run_studio.py
if errorlevel 1 pause