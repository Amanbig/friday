@echo off
rem Double-click to start Friday without a console window. For its messages, use run.ps1 instead.
cd /d "%~dp0..\.."
if not exist ".venv\Scripts\pythonw.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m friday %*
